"""Tests for Factory Host FastAPI server, host routes, in-process workers, and maintenance endpoints."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from sandbox.apps import FactoryStateStore, set_default_store, set_launch_dispatcher
from sandbox.cli import create_parser, validate_args
from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.deployments import _admission
from sandbox.main import (
    REMOTE_LAUNCH_TIMEOUT_SECS,
    REMOTE_REQUEST_TIMEOUT_SECS,
    run_remote_launch,
    run_remote_request,
    run_sandbox_launch,
)
from sandbox.quotas import set_refresh_dispatcher
from sandbox.config import collect_control_plane_secrets_dict, resolve_web_ui_credentials
from sandbox.provenance import resolve_host_software_factory_provenance
from sandbox.server import configure_host_backend, create_server_app, seed_modal_environment_from_tokens
from sandbox.web import app as web_app
import pytest

pytestmark = pytest.mark.slow_sandbox

AUTH_ENV = {
    "WEB_UI_USERNAME": "admin",
    "WEB_UI_PASSWORD": "secretpassword",
}
BASIC_AUTH_HEADER = {
    "Authorization": f"Basic {base64.b64encode(b'admin:secretpassword').decode('utf-8')}",
}


class TestFactoryHostServerAndRoutes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = FactoryStateStore(root_dir=Path(self.tmp.name))
        set_default_store(self.store)
        _admission.local_tracker.reset()
        self.client = TestClient(web_app)

    def tearDown(self):
        set_launch_dispatcher(None)
        set_refresh_dispatcher(None)
        set_default_store(None)
        _admission.local_tracker.reset()
        self.tmp.cleanup()

    def test_health_check(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "app": "factory-backend"})

    @patch.dict("os.environ", AUTH_ENV)
    def test_auth_enforcement_missing_and_invalid(self):
        res_missing = self.client.post("/launch", json={})
        self.assertEqual(res_missing.status_code, 401)
        res_scheme = self.client.post("/launch", json={}, headers={"Authorization": "Bearer secret"})
        self.assertEqual(res_scheme.status_code, 401)
        bad = base64.b64encode(b"admin:wrong").decode("utf-8")
        res_bad = self.client.post("/launch", json={}, headers={"Authorization": f"Basic {bad}"})
        self.assertEqual(res_bad.status_code, 401)

    @patch.dict("os.environ", {}, clear=True)
    def test_auth_error_when_server_credentials_unset(self):
        response = self.client.post("/launch", json={"name": "test-app"}, headers=BASIC_AUTH_HEADER)
        self.assertEqual(response.status_code, 500)
        self.assertIn("Server authentication misconfigured", response.json()["detail"])

    @patch.dict("os.environ", AUTH_ENV)
    @patch("sandbox.launcher.launch_sandbox")
    def test_launch_endpoint_returns_launch_response(self, mock_launch):
        # Failure translation and snapshot routes are covered across every surface in
        # test_launch_surface_contract.py and test_outcomes.py.
        mock_launch.return_value = (
            MagicMock(),
            LaunchResponse(
                sandbox_id="sb-test-99",
                app_name="my-app",
                sandbox_name="my-app-abcdef12",
                ssh_info=("ssh.modal.pub", 2222),
                t3_url="https://test.modal.run",
                t3_pair_url="https://test.modal.run/pair#token=abc",
            ),
        )
        response = self.client.post("/launch", json={"name": "my-app", "t3": True}, headers=BASIC_AUTH_HEADER)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["sandbox_id"], "sb-test-99")
        self.assertEqual(response.json()["t3_pair_url"], "https://test.modal.run/pair#token=abc")
        launched_req = mock_launch.call_args[0][0]
        self.assertEqual(launched_req.name, "my-app")
        self.assertNotIn("t3", LaunchRequest.model_fields)

    def test_internal_maintenance_endpoints_and_gate_persistence(self):
        env = {
            **AUTH_ENV,
            "FACTORY_BACKEND_LOCAL": "1",
            "FACTORY_MAINTENANCE_TRACKING": "1",
        }
        with patch.dict("os.environ", env, clear=False):
            # Auth required on maintenance control endpoints.
            self.assertEqual(self.client.get("/api/internal/maintenance/status").status_code, 401)
            self.assertEqual(self.client.post("/api/internal/maintenance/close", json={"owner": "d1"}).status_code, 401)

            close_res = self.client.post(
                "/api/internal/maintenance/close",
                json={"owner": "deploy-1"},
                headers=BASIC_AUTH_HEADER,
            )
            self.assertEqual(close_res.status_code, 200)
            self.assertEqual(close_res.json(), {"owner": "deploy-1", "active": {}})

            # Conflicting owner rejected with 409.
            conflict_res = self.client.post(
                "/api/internal/maintenance/close",
                json={"owner": "deploy-2"},
                headers=BASIC_AUTH_HEADER,
            )
            self.assertEqual(conflict_res.status_code, 409)

            # Mutating route blocked with 503 while closed; health, version, and maintenance endpoints remain open.
            write_blocked = self.client.post("/api/apps/app-x/relaunch", headers=BASIC_AUTH_HEADER)
            self.assertEqual(write_blocked.status_code, 503)
            self.assertEqual(self.client.get("/health").status_code, 200)
            self.assertEqual(self.client.get("/api/version", headers=BASIC_AUTH_HEADER).status_code, 200)

            # Gate owner survives process/store restart in dedicated SQLite maintenance table.
            restarted = FactoryStateStore(db_path=self.store.db_path)
            self.assertEqual(restarted.get_maintenance_owner(), "deploy-1")
            with restarted._tx(read_only=True) as conn:
                self.assertEqual(conn.execute("SELECT owner FROM maintenance WHERE id = 1").fetchone()[0], "deploy-1")
                self.assertIsNone(conn.execute("SELECT name FROM singletons WHERE name = 'maintenance'").fetchone())

            status_res = self.client.get("/api/internal/maintenance/status", headers=BASIC_AUTH_HEADER)
            self.assertEqual(status_res.status_code, 200)
            self.assertEqual(status_res.json()["owner"], "deploy-1")

            # Wrong owner cannot open.
            self.assertEqual(
                self.client.post(
                    "/api/internal/maintenance/open",
                    json={"owner": "deploy-2"},
                    headers=BASIC_AUTH_HEADER,
                ).status_code,
                409,
            )

            # Right owner opens cleanly even while gate was closed.
            open_res = self.client.post(
                "/api/internal/maintenance/open",
                json={"owner": "deploy-1"},
                headers=BASIC_AUTH_HEADER,
            )
            self.assertEqual(open_res.status_code, 200)
            self.assertIsNone(restarted.get_maintenance_owner())

    def test_configure_host_backend_seeds_modal_tokens_and_tracks_background_work(self):
        modal_tokens = json.dumps(
            [
                {
                    "name": "prod",
                    "token_id": "ak-prod-1",
                    "token_secret": "as-prod-1",
                    "environment": "prod-env",
                    "active": True,
                }
            ]
        )
        env = {
            **AUTH_ENV,
            "MODAL_TOKENS": modal_tokens,
            "FACTORY_STATE_DB_PATH": str(self.store.db_path),
            # A Factory Host stack declares its role and data directory explicitly (issue #765).
            "FACTORY_INSTANCE_ROLE": "live",
            "FACTORY_DATA_DIR": str(self.store.db_path.parent),
        }
        with patch.dict("os.environ", env, clear=True):
            seed_modal_environment_from_tokens()
            self.assertEqual(os.environ.get("MODAL_TOKEN_ID"), "ak-prod-1")
            self.assertEqual(os.environ.get("MODAL_TOKEN_SECRET"), "as-prod-1")
            self.assertEqual(os.environ.get("MODAL_ENVIRONMENT"), "prod-env")

            started = threading.Event()
            release = threading.Event()

            def slow_worker(_store_arg, _run):
                started.set()
                release.wait(timeout=3)
                return MagicMock()

            with patch("sandbox.server.execute_refresh", side_effect=slow_worker):
                app = create_server_app()
                configure_host_backend(db_path=self.store.db_path)
                self.assertEqual(os.environ.get("FACTORY_BACKEND_LOCAL"), "1")
                self.assertEqual(os.environ.get("FACTORY_MAINTENANCE_TRACKING"), "1")
                self.assertIsNotNone(app)

                from sandbox.quotas import _routes as quotas_routes

                assert quotas_routes._dispatch is not None
                thread = quotas_routes._dispatch({"id": "run-1"})
                self.assertTrue(started.wait(timeout=2))
                active_tickets = _admission.local_tracker.admission_status()["active"]
                self.assertEqual(list(active_tickets.values()), ["Quota refresh"])
                release.set()
                thread.join(timeout=2)
                self.assertEqual(_admission.local_tracker.admission_status()["active"], {})

    def test_lifespan_runs_the_quota_timer_with_the_shared_dispatcher_and_stops_it_on_shutdown(self):
        from sandbox.quotas import _routes as quotas_routes
        env = {
            **AUTH_ENV,
            "FACTORY_STATE_DB_PATH": str(self.store.db_path),
            "FACTORY_INSTANCE_ROLE": "live",
            "FACTORY_DATA_DIR": str(self.store.db_path.parent),
        }
        with patch.dict("os.environ", env, clear=True), \
                patch("sandbox.server.start_t3_connect_worker", return_value=MagicMock()) as connect, \
                patch("sandbox.server.start_quota_scheduler") as start_timer:
            stop_timer = start_timer.return_value
            with TestClient(create_server_app(db_path=self.store.db_path)):
                start_timer.assert_called_once()
                timer_store, timer_dispatch = start_timer.call_args.args
                self.assertIs(timer_store, connect.call_args.args[0])
                self.assertIs(timer_dispatch, quotas_routes._dispatch)
                stop_timer.assert_not_called()
            stop_timer.assert_called_once_with()
        set_default_store(None)

    def test_credentials_and_secrets_collection(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / ".env").write_text("WEB_UI_USERNAME=u\nWEB_UI_PASSWORD=p\nGH_TOKEN=g\n", encoding="utf-8")
            with patch.dict("os.environ", {}, clear=True):
                creds = resolve_web_ui_credentials(repo_root=root, enforce=True)
                self.assertEqual(creds["WEB_UI_USERNAME"], "u")
                collected = collect_control_plane_secrets_dict(
                    repo_root=root,
                    provenance=resolve_host_software_factory_provenance(root),
                )
                self.assertEqual(collected["GH_TOKEN"], "g")


class TestCliRemoteClient(unittest.TestCase):
    def test_remote_client_uses_checkout_env_after_package_move(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "GLOSSARY.md").touch()
            (root / ".env").write_text("WEB_UI_USERNAME=admin\nWEB_UI_PASSWORD=secretpassword\n")
            package_file = root / "sandboxes" / "sandbox" / "config.py"
            with (
                patch("sandbox.config.__file__", str(package_file)),
                patch.dict("os.environ", {}, clear=True),
                patch("sandbox.main.urllib.request.urlopen") as send,
            ):
                send.return_value.__enter__.return_value.read.return_value = b"{}"
                self.assertEqual(run_remote_request("https://example.invalid", "/launch", {}), {})
                self.assertEqual(send.call_args.args[0].get_header("Authorization"), BASIC_AUTH_HEADER["Authorization"])

    def test_remote_request_timeout_says_the_launch_may_still_be_running(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "GLOSSARY.md").touch()
            (root / ".env").write_text("WEB_UI_USERNAME=admin\nWEB_UI_PASSWORD=secretpassword\n")
            package_file = root / "sandboxes" / "sandbox" / "config.py"
            with (
                patch("sandbox.config.__file__", str(package_file)),
                patch.dict("os.environ", {}, clear=True),
                patch("sandbox.main.urllib.request.urlopen", side_effect=TimeoutError("timed out")),
            ):
                with self.assertRaisesRegex(RuntimeError, "may still be running"):
                    run_remote_request("https://example.invalid", "/launch", {}, timeout=5)

    @patch("sandbox.main.display_launch_summary")
    @patch("sandbox.main.run_remote_request", return_value={"sandbox_id": "sb-r", "app_name": "a", "sandbox_name": "n"})
    def test_remote_launch_waits_longer_than_an_ordinary_request(self, mock_request, _display):
        parser = create_parser()
        args = parser.parse_args([
            "--remote", "--endpoint-url", "https://api.example.invalid", "--name", "app-remote", "--no-ssh-config",
        ])
        run_remote_launch(args, parser=parser)
        self.assertEqual(mock_request.call_args.kwargs["timeout"], REMOTE_LAUNCH_TIMEOUT_SECS)
        self.assertGreater(REMOTE_LAUNCH_TIMEOUT_SECS, REMOTE_REQUEST_TIMEOUT_SECS)

    @patch.dict("os.environ", AUTH_ENV)
    @patch("sandbox.formatting.print_access_info")
    @patch("sandbox.main.run_remote_request")
    def test_remote_launch_and_snapshot_delegation(self, mock_request, mock_print):
        mock_request.return_value = {
            "sandbox_id": "sb-remote-1",
            "app_name": "remote-app",
            "sandbox_name": "remote-app-12345678",
            "ssh_info": ["ssh.modal.pub", 2200],
            "cloudflare_enabled": True,
        }
        parser = create_parser()
        args = parser.parse_args(["--remote", "--endpoint-url", "https://custom.modal.run", "--name", "remote-app"])
        validate_args(parser, args)
        run_sandbox_launch(args, parser=parser)
        mock_request.assert_called_once()
        mock_print.assert_called_once()


if __name__ == "__main__":
    unittest.main()
