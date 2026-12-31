"""Unit tests for `modal-sandbox infra dashboard`: live deploy, Preview deploy, routing and teardown."""

from __future__ import annotations

import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sandbox._dashboard_env import (
    PREVIEW_DASHBOARD_ORIGIN,
    STAGING_TARGET,
    build_dashboard_remote_env,
    build_factory_backend_remote_env,
    build_staging_remote_env,
)
from sandbox.dashboard_deploy import (
    DASHBOARD_TARGET,
    deploy_dashboard,
    deploy_staging,
    find_dashboard_source_dir,
    teardown_staging,
)
from sandbox.infra_deploy import VpsSshConfig
from sandbox.main import main as sandbox_main
from sandbox.preview_release import PreviewRelease, staging_route_snippet
from sandbox.vercel._alias import AliasResult

COMMIT = "c" * 40


class FakePreview:
    def __init__(self, events, *, states=("READY",), alias_state="aliased", release_error=None):
        self.events = events
        self.states = list(states)
        self.alias_state = alias_state
        self.release_error = release_error

    def release(self, commit):
        self.events.append(("release", commit))
        if self.release_error:
            raise self.release_error
        return PreviewRelease(deployment_id="dpl_123", url="factory-dashboard-abc.vercel.app", state="BUILDING")

    def deployment_state(self, deployment_id):
        self.events.append(("state", deployment_id))
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def alias(self, deployment_url):
        self.events.append(("alias", deployment_url))
        return AliasResult(
            alias="sf-factory-preview.vercel.app", deployment=deployment_url, state=self.alias_state,
            detail="Vercel refused" if self.alias_state != "aliased" else None,
        )


class TestDashboardDeploy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        source = self.tmp_path / "dashboard"
        source.mkdir()
        (source / "deploy.sh").touch()
        (source / "docker-compose.stack.yml").touch()
        self.key_file = self.tmp_path / "vps_key"
        self.key_file.write_text("dummy", encoding="utf-8")
        self.key_file.chmod(0o600)
        self.vps_config = VpsSshConfig(host="1.2.3.4", key_path=self.key_file, remote_dir="/opt/sandbox-dashboard")

    def tearDown(self):
        self.tmp.cleanup()

    def test_find_source_dir_and_env_builder(self):
        dash_dir = find_dashboard_source_dir()
        self.assertTrue((dash_dir / "deploy.sh").is_file())
        self.assertTrue((dash_dir / "docker-compose.stack.yml").is_file())
        env_vars = build_dashboard_remote_env(
            control_plane_url="https://ws.modal.run", username="admin", password="secret",
            base_domain="apps.example.com", container_name="dash-web", compose_project="dash-project",
            dashboard_commit="abc1234",
        )
        self.assertEqual(env_vars["SANDBOX_CONTROL_PLANE_URL"], "https://ws.modal.run")
        self.assertEqual(env_vars["APPS_BASE_DOMAIN"], "apps.example.com")
        self.assertEqual(env_vars["NEXT_PUBLIC_DASHBOARD_COMMIT"], "abc1234")

    def test_target_constants_and_no_host_web_container_in_live_env(self):
        self.assertEqual(DASHBOARD_TARGET.remote_dir, "/opt/sandbox-dashboard")
        self.assertEqual(DASHBOARD_TARGET.container_name, "factory-backend")
        self.assertEqual(STAGING_TARGET.remote_dir, "/opt/factory-staging")
        env = build_factory_backend_remote_env(
            self.tmp_path, {"APPS_BASE_DOMAIN": "apps.example.com"},
            base_domain="apps.example.com", control_plane_url="http://factory-backend:8000",
            username="admin", password="secret", dashboard_commit=COMMIT, image_vars={},
        )
        self.assertNotIn("DASHBOARD_CONTAINER_NAME", env)
        self.assertEqual(env["DASHBOARD_COMPOSE_PROJECT"], "sandbox-dashboard")
        self.assertEqual(env["FACTORY_INSTANCE_ROLE"], "live")

    def test_factory_backend_env_passes_secrets_store_cutover_flags(self):
        with patch.dict(os.environ, {}, clear=True):
            env = build_factory_backend_remote_env(
                self.tmp_path,
                {
                    "APPS_BASE_DOMAIN": "apps.example.com",
                    "SECRETS_STORE_ENABLED": "1",
                    "SECRETS_STORE_URL": "http://172.24.0.1:8790",
                    "SECRETS_STORE_TOKEN": "host-only-token",
                },
                base_domain="apps.example.com", control_plane_url="http://factory-backend:8000",
                username="admin", password="secret", dashboard_commit=COMMIT, image_vars={},
            )
        self.assertEqual(env["SECRETS_STORE_ENABLED"], "1")
        self.assertEqual(env["SECRETS_STORE_URL"], "http://172.24.0.1:8790")
        self.assertEqual(env["SECRETS_STORE_TOKEN"], "host-only-token")

    def test_staging_credentials_fall_back_to_the_live_pair(self):
        from sandbox.dashboard_stack_deploy import resolve_deploy_credentials

        creds = resolve_deploy_credentials(
            self.tmp_path, {"WEB_UI_USERNAME": "live-user", "WEB_UI_PASSWORD": "live-secret"}, staging=True,
        )
        self.assertEqual(creds, {"WEB_UI_USERNAME": "live-user", "WEB_UI_PASSWORD": "live-secret"})
        creds = resolve_deploy_credentials(
            self.tmp_path,
            {
                "WEB_UI_USERNAME": "live-user", "WEB_UI_PASSWORD": "live-secret",
                "STAGING_WEB_UI_USERNAME": "staging-user", "STAGING_WEB_UI_PASSWORD": "staging-secret",
            },
            staging=True,
        )
        self.assertEqual(creds, {"WEB_UI_USERNAME": "staging-user", "WEB_UI_PASSWORD": "staging-secret"})

    def test_staging_env_excludes_live_only_settings(self):
        env = build_staging_remote_env(
            self.tmp_path,
            {"APPS_BASE_DOMAIN": "apps.example.com", "GH_TOKEN": "gh", "GH_ORG_NAME": "org",
             "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard"},
            base_domain="apps.example.com", username="staging-user", password="staging-secret",
            dashboard_commit="d" * 40,
        )
        self.assertEqual(env["T3_HOST_PUBLIC_URL"], "")
        self.assertEqual(env["FACTORY_INSTANCE_ROLE"], "staging")
        self.assertEqual(env["FACTORY_DATA_DIR"], "/opt/factory-preview/.data")
        self.assertEqual(env["FACTORY_DASHBOARD_VERCEL_PROJECT_ID"], "prj-dashboard")

    def test_staging_env_refuses_a_missing_or_blank_project_id_by_name(self):
        for project_id in (None, "", "   "):
            with self.subTest(project_id=project_id), patch.dict(os.environ, {}, clear=True):
                env_map = {"APPS_BASE_DOMAIN": "apps.example.com"}
                if project_id is not None:
                    env_map["FACTORY_DASHBOARD_VERCEL_PROJECT_ID"] = project_id
                with self.assertRaisesRegex(ValueError, "FACTORY_DASHBOARD_VERCEL_PROJECT_ID"):
                    build_staging_remote_env(
                        self.tmp_path, env_map, base_domain="apps.example.com",
                        username="staging-user", password="staging-secret", dashboard_commit=COMMIT,
                    )

    def _staging_dotenv(self):
        return {
            "APPS_BASE_DOMAIN": "apps.example.com",
            "CLOUDFLARE_DNS_API_TOKEN": "cf-tok",
            "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
            "WEB_UI_USERNAME": "live-user",
            "WEB_UI_PASSWORD": "live-secret",
        }

    def test_deploy_staging_routes_to_preview_and_owns_release_alias_verify_retire(self):
        dotenv = self._staging_dotenv()
        events: list = []
        seen: dict = {}
        platform = FakePreview(events)
        retire_calls: list = []

        def fake_stack(cfg, target, **kwargs):
            seen["target"] = target
            seen["stack"] = kwargs
            ok, msg = kwargs["wire_caddy_fn"](
                cfg, "apps.example.com", "http://factory-staging-backend:8000", "cf-tok",
                dotenv, self.tmp_path,
            )
            self.assertTrue(ok, msg)
            kwargs["after_wire_fn"]("apps.example.com", {"WEB_UI_USERNAME": "live-user", "WEB_UI_PASSWORD": "live-secret"})
            return 0

        with (
            patch.dict(os.environ, dotenv, clear=True),
            patch("sandbox.staging_deploy.deploy_vps_nextjs_stack", side_effect=fake_stack),
            patch("sandbox.staging_deploy.ensure_app_caddy_route", return_value=(True, "Routed")) as route,
            patch("sandbox.staging_deploy.verify_preview_backend") as verify,
            patch("sandbox.staging_deploy.retire_preview_web") as retire,
            patch("sandbox.staging_deploy.parse_env_file", return_value=dotenv),
        ):
            code = deploy_staging(
                self.vps_config, factory_root=self.tmp_path, dotenv=dotenv, dashboard_commit=COMMIT,
                ensure_images_fn=lambda *_a, **_kw: {}, stream=False,
                preview_fn=lambda values, domain: platform,
                revision_fn=lambda: COMMIT,
                retire_fn=lambda cfg, domain: retire_calls.append((cfg, domain)),
                sleep=lambda _seconds: None,
            )

        self.assertEqual(code, 0)
        self.assertEqual(seen["target"], STAGING_TARGET)
        self.assertEqual(seen["stack"]["services"], ("factory-staging-backend",))
        self.assertEqual(seen["stack"]["control_plane_url"], "http://factory-staging-backend:8000")
        route_kwargs = route.call_args.kwargs
        self.assertEqual(
            route_kwargs["route_content"],
            staging_route_snippet(
                "staging.apps.example.com", "http://factory-staging-backend:8000", "apps.example.com",
                web_upstream=None,
            ),
        )
        self.assertIn(PREVIEW_DASHBOARD_ORIGIN, route_kwargs["route_content"])
        self.assertNotIn("factory-staging-web:3000", route_kwargs["route_content"])
        self.assertFalse(route_kwargs["bootstrap_wildcard"])
        verify.assert_called_once()
        self.assertEqual(events, [
            ("release", COMMIT),
            ("state", "dpl_123"),
            ("alias", "factory-dashboard-abc.vercel.app"),
        ])
        self.assertEqual(retire_calls, [(self.vps_config, "apps.example.com")])
        retire.assert_not_called()

    def test_deploy_staging_fails_without_retiring_when_alias_is_refused(self):
        dotenv = self._staging_dotenv()
        events: list = []
        retire_calls: list = []
        platform = FakePreview(events, alias_state="failed")

        with (
            patch.dict(os.environ, dotenv, clear=True),
            patch("sandbox.staging_deploy.deploy_vps_nextjs_stack", return_value=0),
            patch("sandbox.staging_deploy.ensure_app_caddy_route", return_value=(True, "Routed")),
            patch("sandbox.staging_deploy.verify_preview_backend"),
            patch("sandbox.staging_deploy.parse_env_file", return_value=dotenv),
        ):
            code = deploy_staging(
                self.vps_config, factory_root=self.tmp_path, dotenv=dotenv, dashboard_commit=COMMIT,
                ensure_images_fn=lambda *_a, **_kw: {}, preview_fn=lambda *_: platform,
                revision_fn=lambda: COMMIT, retire_fn=lambda *_: retire_calls.append(True),
                sleep=lambda _seconds: None,
            )

        self.assertEqual(code, 1)
        self.assertEqual(retire_calls, [])

    def test_deploy_staging_fails_on_a_failed_vercel_deployment(self):
        dotenv = self._staging_dotenv()
        events: list = []
        platform = FakePreview(events, states=("ERROR",))

        with (
            patch.dict(os.environ, dotenv, clear=True),
            patch("sandbox.staging_deploy.deploy_vps_nextjs_stack", return_value=0),
            patch("sandbox.staging_deploy.ensure_app_caddy_route", return_value=(True, "Routed")),
            patch("sandbox.staging_deploy.verify_preview_backend"),
            patch("sandbox.staging_deploy.parse_env_file", return_value=dotenv),
        ):
            code = deploy_staging(
                self.vps_config, factory_root=self.tmp_path, dotenv=dotenv, dashboard_commit=COMMIT,
                ensure_images_fn=lambda *_a, **_kw: {}, preview_fn=lambda *_: platform,
                sleep=lambda _seconds: None,
            )

        self.assertEqual(code, 1)
        self.assertEqual(events, [("release", COMMIT), ("state", "dpl_123")])

    def test_teardown_staging_preserves_data_unless_purged(self):
        with (
            patch("sandbox.staging_deploy.remove_app_caddy_route", return_value=(True, "Removed")),
            patch("sandbox.staging_deploy.subprocess.run") as mock_run,
        ):
            mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
            self.assertEqual(teardown_staging(self.vps_config, stream=False), 0)
            script = mock_run.call_args.args[0][-1]
            self.assertIn("/opt/factory-staging", script)
            self.assertIn("docker-compose.stack.yml", script)
            self.assertNotIn("rm -rf", script)
            self.assertEqual(teardown_staging(self.vps_config, purge_data=True, stream=False), 0)
            script = mock_run.call_args.args[0][-1]
            self.assertIn("rm -rf /opt/factory-staging/.data", script)

    @patch("sandbox.dashboard_deploy.teardown_staging", return_value=0)
    @patch("sandbox.dashboard_deploy.resolve_vps_ssh_config")
    def test_modal_sandbox_infra_dashboard_staging_down(self, mock_cfg, mock_teardown):
        mock_cfg.return_value = self.vps_config
        with (
            patch.object(sys, "argv", ["modal-sandbox", "infra", "dashboard", "--staging", "--down", "--purge-data"]),
            self.assertRaises(SystemExit) as ctx,
        ):
            sandbox_main()
        self.assertEqual(ctx.exception.code, 0)
        mock_teardown.assert_called_once_with(self.vps_config, purge_data=True)

    def test_staging_flags_require_staging(self):
        from sandbox.dashboard_deploy import main as dashboard_main

        for bad in (["--down"], ["--purge-data"]):
            with self.assertRaises(SystemExit) as ctx:
                dashboard_main(bad)
            self.assertEqual(ctx.exception.code, 2)

    @patch("sandbox.dashboard_deploy._check_backend_version")
    @patch("sandbox.dashboard_deploy.verify_public_usage")
    @patch("sandbox.dashboard_stack_deploy.cleanup_legacy_staging_dashboard")
    @patch("sandbox.dashboard_stack_deploy.cleanup_legacy_deployment_stack", return_value=False)
    @patch("sandbox.dashboard_deploy.setup_reverse_proxy", return_value=(True, "Apex ok"))
    @patch("sandbox.dashboard_stack_deploy.execute_remote_dashboard_deploy", return_value=(0, ""))
    @patch("sandbox.dashboard_stack_deploy._write_remote_b64", return_value=(True, "ok"))
    @patch("sandbox.dashboard_deploy.sync_dashboard_to_vps", return_value=True)
    @patch("sandbox.dashboard_stack_deploy.check_remote_docker", return_value=(True, "Docker ok"))
    @patch("sandbox.dashboard_stack_deploy.check_ssh_connection", return_value=True)
    @patch("sandbox.dashboard_stack_deploy.caddy_preflight", return_value=None)
    def test_deploy_dashboard_apex(
        self, _caddy, _ssh, _docker, _sync, mock_write, _exec, mock_proxy, _cleanup, mock_legacy, _canary, _version,
    ):
        dotenv = {
            "APPS_BASE_DOMAIN": "apps.example.com", "CLOUDFLARE_DNS_API_TOKEN": "cf-tok",
            "GH_TOKEN": "ghp_runtime", "WEB_UI_USERNAME": "admin", "WEB_UI_PASSWORD": "secret",
            "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
        }
        with patch.dict(os.environ, dotenv, clear=True):
            code = deploy_dashboard(
                self.vps_config, factory_root=self.tmp_path, dotenv=dotenv,
                dashboard_commit="a" * 40,
                ensure_images_fn=lambda stack, commit, **_kw: {
                    "FACTORY_BACKEND_IMAGE": f"ghcr.io/youngmahesh/software-factory-factory-backend:sha-{commit}",
                },
                stream=False,
            )
        self.assertEqual(code, 0)
        self.assertEqual(mock_write.call_args_list[0].args[1], "/opt/sandbox-dashboard/.env")
        written_env = mock_write.call_args_list[0].args[2]
        self.assertIn("SANDBOX_CONTROL_PLANE_URL=http://factory-backend:8000", written_env)
        self.assertIn("FACTORY_INSTANCE_ROLE=live", written_env)
        self.assertIn("FACTORY_DATA_DIR=/opt/sandbox-dashboard/.data", written_env)
        self.assertNotIn("DASHBOARD_CONTAINER_NAME", written_env)
        mock_proxy.assert_called_once()
        self.assertTrue(mock_proxy.call_args.kwargs["wildcard"])
        self.assertEqual(mock_proxy.call_args.kwargs["dashboard_upstream"], "factory-backend:8000")
        self.assertIn("@factory_host_api host api.apps.example.com", mock_proxy.call_args.kwargs["host_api_route"])
        self.assertNotIn("/deployment-api", mock_proxy.call_args.kwargs["host_api_route"])
        mock_legacy.assert_called_once()


    def test_dashboard_deploy_aborts_before_sync_when_legacy_cleanup_fails(self):
        dotenv = {
            "APPS_BASE_DOMAIN": "apps.example.com", "CLOUDFLARE_DNS_API_TOKEN": "cf-tok",
            "WEB_UI_USERNAME": "admin", "WEB_UI_PASSWORD": "secret",
            "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
        }
        with (
            patch.dict(os.environ, dotenv, clear=True),
            patch("sandbox.dashboard_stack_deploy.caddy_preflight", return_value=None),
            patch("sandbox.dashboard_stack_deploy.check_ssh_connection", return_value=True),
            patch("sandbox.dashboard_stack_deploy.check_remote_docker", return_value=(True, "Docker ok")),
            patch(
                "sandbox.dashboard_stack_deploy.cleanup_legacy_deployment_stack",
                side_effect=RuntimeError("cleanup failed"),
            ),
            patch("sandbox.dashboard_deploy.sync_dashboard_to_vps") as sync,
            patch("sandbox.dashboard_stack_deploy.execute_remote_dashboard_deploy") as execute,
        ):
            code = deploy_dashboard(
                self.vps_config, factory_root=self.tmp_path, dotenv=dotenv,
                dashboard_commit="a" * 40,
                ensure_images_fn=lambda stack, commit, **_kw: {
                    "FACTORY_BACKEND_IMAGE": f"ghcr.io/youngmahesh/software-factory-factory-backend:sha-{commit}",
                },
                stream=False,
            )
        self.assertEqual(code, 1)
        sync.assert_not_called()
        execute.assert_not_called()

    @patch("sandbox.dashboard_deploy.deploy_dashboard", return_value=0)
    @patch("sandbox.dashboard_deploy.resolve_vps_ssh_config")
    def test_modal_sandbox_infra_cli_routing_and_retired_commands(self, mock_cfg, mock_deploy_dash):
        mock_cfg.return_value = self.vps_config
        with patch.object(sys, "argv", ["modal-sandbox", "infra", "dashboard"]), \
                self.assertRaises(SystemExit) as ctx:
            sandbox_main()
        self.assertEqual(ctx.exception.code, 0)
        mock_deploy_dash.assert_called_once()
        self.assertEqual(mock_cfg.call_args.kwargs["remote_dir"], "/opt/sandbox-dashboard")
        for retired in ("deployer", "deployment-backend"):
            stderr = io.StringIO()
            with patch.object(sys, "argv", ["modal-sandbox", "infra", retired]), \
                    self.assertRaises(SystemExit) as ctx, \
                    patch.object(sys, "stderr", stderr):
                sandbox_main()
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn("Unknown infra subcommand", stderr.getvalue())

    @patch("sandbox.dashboard_deploy.resolve_vps_ssh_config")
    def test_modal_sandbox_deployment_command_is_retired(self, mock_cfg):
        stderr = io.StringIO()
        with (
            patch.object(sys, "argv", ["modal-sandbox", "deployment", "status"]),
            patch("sandbox.main.run_sandbox_launch") as launch,
            patch("sandbox.main.launch_sandbox") as launch_sdk,
            patch.object(sys, "stderr", stderr),
            self.assertRaises(SystemExit) as ctx,
        ):
            sandbox_main()
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("unrecognized arguments: deployment status", stderr.getvalue())
        launch.assert_not_called()
        launch_sdk.assert_not_called()
        mock_cfg.assert_not_called()

    def test_staging_stack_deploy_does_not_run_host_wide_cleanup(self):
        from sandbox.dashboard_stack_deploy import deploy_vps_nextjs_stack

        dotenv = {
            "APPS_BASE_DOMAIN": "apps.example.com",
            "CLOUDFLARE_DNS_API_TOKEN": "cf-tok",
            "WEB_UI_USERNAME": "admin",
            "WEB_UI_PASSWORD": "secret",
            "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
        }
        with (
            patch.dict(os.environ, dotenv, clear=True),
            patch("sandbox.dashboard_stack_deploy.caddy_preflight", return_value=None),
            patch("sandbox.dashboard_stack_deploy.check_ssh_connection", return_value=True),
            patch("sandbox.dashboard_stack_deploy.check_remote_docker", return_value=(True, "Docker ok")),
            patch("sandbox.dashboard_stack_deploy.cleanup_legacy_deployment_stack") as cleanup,
        ):
            code = deploy_vps_nextjs_stack(
                self.vps_config, STAGING_TARGET, stack_key="dashboard",
                sync_fn=lambda *_a: False,
                find_source_fn=lambda _=None: self.tmp_path,
                wire_caddy_fn=lambda *_a: (True, "ok"),
                factory_root=self.tmp_path, dotenv=dotenv, dashboard_commit=COMMIT,
                ensure_images_fn=lambda *_a, **_k: {}, stream=False,
            )

        self.assertEqual(code, 1)
        cleanup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
