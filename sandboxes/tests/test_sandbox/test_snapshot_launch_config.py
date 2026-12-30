"""Tests for retained Sandbox Launch Configuration across fresh launch, snapshot capture, restore, and Q10 failures."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import unittest
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from sandbox.apps._features import SandboxFeatures
from sandbox.apps._models import FactoryAppRecord, LaunchRequestRecord
from sandbox.apps._store import get_default_store
from sandbox.cli import create_parser
from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.launch_options import (
    SandboxLaunchConfiguration,
    SnapshotFrozenError,
    SnapshotLaunchConfigError,
    resolve_snapshot_launch_request,
)
from sandbox.main import main as cli_main, run_sandbox_launch
from sandbox.snapshots import capture_sandbox_snapshot, snapshot_summary_view
from sandbox.web import app

pytestmark = pytest.mark.slow_sandbox


def _full_config(**overrides: object) -> SandboxLaunchConfiguration:
    base: dict[str, object] = {
        "vm": True,
        "memory": 4,
        "admin": True,
        "modal": True,
        "sops": True,
        "react_native": True,
        "metro_port": 9000,
        "no_cloudflare": True,
        "xfce": True,
        "xfce_port": 3005,
        "xfce_password": "secret-vnc-password",
        "testing": False,
        "repo": "software-factory",
        "github_branch": "dev",
    }
    base.update(overrides)
    return SandboxLaunchConfiguration(**base)  # type: ignore[arg-type]


def _mock_response(sandbox_id: str = "sb-new", *, is_vm: bool = True) -> LaunchResponse:
    return LaunchResponse(
        sandbox_id=sandbox_id,
        app_name="demo",
        sandbox_name=f"demo-{sandbox_id}",
        is_vm=is_vm,
        memory_gb=4 if is_vm else None,
        cloudflare_enabled=False,
        sops_enabled=True,
    )


def _client() -> TestClient:
    auth = base64.b64encode(b"testadmin:testpassword").decode("utf-8")
    return TestClient(app, headers={"Authorization": f"Basic {auth}"})


def _mock_sandbox_handle(image_id: str) -> MagicMock:
    sb = MagicMock()
    sb.get_tags.return_value = {"instance_name": "demo-sb"}
    sb.tunnels.return_value = {}
    proc_sync = MagicMock(wait=MagicMock(return_value=0))
    proc_df = MagicMock(wait=MagicMock(return_value=0), stdout=MagicMock(read=MagicMock(return_value="1024\n")))
    proc_other = MagicMock(wait=MagicMock(return_value=1), stdout=MagicMock(read=MagicMock(return_value="")))
    sb.exec.side_effect = lambda *args, **_kw: (
        proc_sync if args and args[0] == "sync" else proc_df if args and "df -B1 /" in args[-1] else proc_other
    )
    sb.snapshot_filesystem.return_value = MagicMock(object_id=image_id)
    return sb


class TestRetainedLaunchConfiguration(unittest.TestCase):
    def setUp(self) -> None:
        self._env = patch.dict(os.environ, {"WEB_UI_USERNAME": "testadmin", "WEB_UI_PASSWORD": "testpassword"})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.store = get_default_store()

    def test_capture_and_restore_roundtrip_is_independent_of_later_repo_defaults_and_redacts_secrets(self) -> None:
        cfg = _full_config()
        client = _client()

        with (
            patch("sandbox.launcher.launch_sandbox", return_value=(MagicMock(), _mock_response("sb-1"))),
            patch("sandbox.web.auto_link_launch", side_effect=lambda resp, **_kw: resp),
            patch("sandbox.web.admin_tooling_defaults", return_value={"modal": True, "sops": True}),
        ):
            res = client.post(
                "/api/sandboxes",
                json={
                    "mode": "repo",
                    "repo": "software-factory",
                    "github_branch": "dev",
                    "name": "demo",
                    "admin": True,
                    "vm": True,
                    "memory": 4,
                    "react_native": True,
                    "metro_port": 9000,
                    "no_cloudflare": True,
                    "xfce": True,
                    "xfce_port": 3005,
                    "xfce_password": "secret-vnc-password",
                },
            )
        self.assertEqual(res.status_code, 200)
        features = self.store.get_sandbox_features("sb-1")
        self.assertIsNotNone(features)
        assert features is not None and features.launch_config is not None
        self.assertEqual(features.launch_config, cfg)

        recorded_snaps: dict[str, dict] = {}

        def _record_snap(**kwargs):
            snap = {
                "image_id": kwargs["image_id"],
                "sandbox_id": kwargs["sandbox_id"],
                "name": kwargs["name"],
                "is_vm": kwargs["is_vm"],
                "profile": kwargs["profile"],
                "repository": kwargs["repository"],
                "launch_config": kwargs["launch_config"].model_dump(),
            }
            recorded_snaps[kwargs["image_id"]] = snap
            return snap

        with (
            patch("modal.Sandbox.from_id", return_value=_mock_sandbox_handle("im-full-1")),
            patch("sandbox.snapshots.record_snapshot", side_effect=_record_snap),
        ):
            snap_res = client.post("/api/sandboxes/sb-1/snapshot", json={"name": "golden-full"})
        self.assertEqual(snap_res.status_code, 200)
        summary = snapshot_summary_view(recorded_snaps["im-full-1"])
        self.assertTrue(summary["restorable"])
        self.assertIsNone(summary["launch_config"]["xfce_password"])
        self.assertTrue(summary["launch_config"]["xfce_password_configured"])

        # Flip repository tooling defaults AFTER capture: snapshot restore must ignore new defaults.
        with (
            patch("sandbox.snapshots.get_snapshot", side_effect=lambda iid, **_kw: recorded_snaps.get(iid)),
            patch("sandbox.web.list_snapshots", side_effect=lambda **_kw: list(recorded_snaps.values())),
            patch("sandbox.launch_options.admin_tooling_defaults", return_value={"modal": False, "sops": False}),
            patch("sandbox.profiles.get_client_for_profile", return_value=MagicMock()),
            patch("sandbox.launcher.launch_sandbox", return_value=(MagicMock(), _mock_response("sb-2"))) as mock_launch,
        ):
            snaps_list = client.get("/api/snapshots").json()
            self.assertTrue(snaps_list[0]["restorable"])
            self.assertIsNone(snaps_list[0]["launch_config"]["xfce_password"])
            self.assertTrue(snaps_list[0]["launch_config"]["xfce_password_configured"])

            restore = client.post("/api/snapshots/im-full-1/launch", json={"name": "resumed-2", "profile": "work"})
        self.assertEqual(restore.status_code, 200)
        restored_req = mock_launch.call_args.args[0]
        self.assertTrue((restored_req.vm, restored_req.modal, restored_req.sops, restored_req.react_native))
        self.assertTrue(restored_req.admin)
        self.assertTrue(summary["launch_config"]["admin"])
        self.assertEqual((restored_req.memory, restored_req.metro_port, restored_req.xfce_port), (4, 9000, 3005))
        self.assertTrue((restored_req.no_cloudflare, restored_req.xfce))
        self.assertEqual(restored_req.xfce_password, "secret-vnc-password")
        resumed_features = self.store.get_sandbox_features("sb-2")
        assert resumed_features is not None and resumed_features.launch_config is not None
        self.assertEqual(resumed_features.launch_config.repo, "software-factory")
        self.assertEqual(resumed_features.launch_config.github_branch, "dev")

    def test_factory_app_view_reports_snapshot_restorable_and_sandbox_snapshotable(self) -> None:
        from sandbox.apps._coordinator import LaunchCoordinator

        self.store.save_app(
            FactoryAppRecord(
                app_id="app-cfg",
                slug="app-cfg",
                title="App Cfg",
                sandbox_id="sb-app",
                status="ready",
            )
        )
        frozen_snap = {"image_id": "im-old", "name": "old", "sandbox_id": "sb-app", "is_vm": False}
        coord = LaunchCoordinator(
            store=self.store,
            list_snapshots_fn=lambda **_kw: [frozen_snap],
            sandbox_from_id_fn=MagicMock(side_effect=RuntimeError("stopped")),
        )
        view = coord.get_app_with_status("app-cfg")
        self.assertFalse(view.snapshot_restorable)
        self.assertFalse(view.sandbox_snapshotable)
        self.assertIsNone(view.snapshot_launch_config)

        cfg = _full_config()
        self.store.record_sandbox_features(SandboxFeatures(sandbox_id="sb-app", launch_config=cfg))
        valid_snap = {
            "image_id": "im-new",
            "name": "new",
            "sandbox_id": "sb-app",
            "is_vm": True,
            "launch_config": cfg.model_dump(),
        }
        coord2 = LaunchCoordinator(
            store=self.store,
            list_snapshots_fn=lambda **_kw: [valid_snap],
            sandbox_from_id_fn=lambda *_a, **_kw: MagicMock(poll=MagicMock(return_value=None)),
        )
        view2 = coord2.get_app_with_status("app-cfg")
        self.assertTrue(view2.snapshot_restorable)
        self.assertTrue(view2.sandbox_snapshotable)
        self.assertIsNotNone(view2.snapshot_launch_config)
        self.assertIsNone(view2.snapshot_launch_config["xfce_password"])
        self.assertTrue(view2.snapshot_launch_config["xfce_password_configured"])

    def test_legacy_snapshot_without_admin_restores_non_admin(self) -> None:
        legacy_config = _full_config().model_dump()
        legacy_config.pop("admin")
        snap = {"image_id": "im-legacy-admin", "launch_config": legacy_config}

        summary = snapshot_summary_view(snap)
        self.assertTrue(summary["restorable"])
        self.assertFalse(summary["launch_config"]["admin"])

        with patch("sandbox.snapshots.get_snapshot", return_value=snap):
            resolved, retained = resolve_snapshot_launch_request(
                LaunchRequest(name="resumed", from_snapshot="im-legacy-admin")
            )
        self.assertFalse(retained.admin)
        self.assertFalse(resolved.admin)

    def test_snapshot_restore_rejects_an_admin_override(self) -> None:
        cfg = _full_config(admin=True)
        snap = {"image_id": "im-admin-fixed", "launch_config": cfg.model_dump()}
        client = _client()

        with patch("sandbox.snapshots.get_snapshot", return_value=snap):
            refused = client.post("/api/snapshots/im-admin-fixed/launch", json={"name": "r", "admin": False})
            conflict = resolve_snapshot_launch_request
            with self.assertRaises(ValueError):
                conflict(LaunchRequest(name="r", from_snapshot="im-admin-fixed", admin=False))
        self.assertEqual(refused.status_code, 400)
        self.assertIn("admin=False", refused.json()["detail"])

    def test_snapshot_capture_blocked_before_modal_calls_when_launch_config_missing(self) -> None:
        self.store.record_sandbox_features(SandboxFeatures(sandbox_id="sb-unrecorded", launch_config=None))
        client = _client()

        with patch("modal.Sandbox.from_id") as mock_from_id:
            with self.assertRaises(SnapshotLaunchConfigError):
                capture_sandbox_snapshot("sb-missing")
            res = client.post("/api/sandboxes/sb-unrecorded/snapshot", json={})
            self.assertEqual(res.status_code, 409)
            self.assertIn("launch configuration", res.json()["detail"].lower())
            with patch("sys.argv", ["modal-sandbox", "--snapshot", "sb-unrecorded"]):
                with self.assertRaises(SystemExit) as exit_ctx:
                    cli_main()
            self.assertEqual(exit_ctx.exception.code, 2)
            mock_from_id.assert_not_called()

    def test_frozen_snapshot_rejected_across_every_restore_surface(self) -> None:
        legacy = {"image_id": "im-frozen", "name": "legacy", "is_vm": False, "repository": "software-factory"}
        partial = {"image_id": "im-partial", "launch_config": {"vm": True}}
        client = _client()

        with patch(
            "sandbox.snapshots.get_snapshot",
            side_effect=lambda iid, **_kw: legacy if iid == "im-frozen" else partial if iid == "im-partial" else None,
        ):
            with self.assertRaises(SnapshotFrozenError):
                resolve_snapshot_launch_request(LaunchRequest(name="r", from_snapshot="im-frozen"))
            with self.assertRaises(SnapshotFrozenError):
                resolve_snapshot_launch_request(LaunchRequest(name="r", from_snapshot="im-partial"))

            res_dash = client.post("/api/snapshots/im-frozen/launch", json={"name": "r"})
            self.assertEqual(res_dash.status_code, 409)
            self.assertIn("frozen", res_dash.json()["detail"].lower())

            res_cli = client.post("/launch", json={"name": "r", "from_snapshot": "im-frozen"})
            self.assertEqual(res_cli.status_code, 409)

            parser = create_parser()
            args = parser.parse_args(["--from-snapshot", "im-frozen", "--name", "r"])
            with self.assertRaises(SystemExit) as cli_exit:
                run_sandbox_launch(args, parser=parser)
            self.assertEqual(cli_exit.exception.code, 2)

    def test_snapshot_restore_allows_matching_fields_and_rejects_conflicts_everywhere(self) -> None:
        cfg = _full_config(vm=True, memory=2, modal=True, sops=False, xfce=False, xfce_port=3000, xfce_password=None, react_native=False, metro_port=8081, no_cloudflare=False)
        snap = {"image_id": "im-fixed", "launch_config": cfg.model_dump()}
        client = _client()

        with (
            patch("sandbox.snapshots.get_snapshot", return_value=snap),
            patch("sandbox.launcher.launch_sandbox", return_value=(MagicMock(), _mock_response("sb-match"))),
        ):
            ok_dash = client.post("/api/snapshots/im-fixed/launch", json={"name": "r", "vm": True, "memory": 2, "modal": True})
            self.assertEqual(ok_dash.status_code, 200)
            ok_remote = client.post("/launch", json={"name": "r", "from_snapshot": "im-fixed", "vm": True, "sops": False})
            self.assertEqual(ok_remote.status_code, 200)

            bad_dash = client.post("/api/snapshots/im-fixed/launch", json={"name": "r", "sops": True})
            self.assertEqual(bad_dash.status_code, 400)
            bad_fc = client.post("/api/snapshots/im-fixed/launch", json={"name": "r", "full_clone": True})
            self.assertEqual(bad_fc.status_code, 400)
            bad_remote = client.post("/launch", json={"name": "r", "from_snapshot": "im-fixed", "modal": False})
            self.assertEqual(bad_remote.status_code, 400)

            parser = create_parser()
            args_conflict = parser.parse_args(["--from-snapshot", "im-fixed", "--name", "r", "--sops"])
            with self.assertRaises(SystemExit) as cli_err:
                run_sandbox_launch(args_conflict, parser=parser)
            self.assertEqual(cli_err.exception.code, 2)

            with patch("sandbox.main.run_remote_request", return_value={"sandbox_id": "sb-r", "app_name": "a", "sandbox_name": "n"}) as mock_req, patch("sandbox.formatting.print_access_info"):
                args_omitted = parser.parse_args(["--remote", "--endpoint-url", "https://cp.test", "--from-snapshot", "im-fixed", "--name", "r", "--no-ssh-config"])
                run_sandbox_launch(args_omitted, parser=parser)
                self.assertEqual(mock_req.call_args.args[2], {"from_snapshot": "im-fixed", "name": "r"})

    def test_q10_save_failure_leaves_sandbox_running_reports_warning_and_blocks_capture(self) -> None:
        client = _client()
        with (
            patch("sandbox.launcher.launch_sandbox", return_value=(MagicMock(), _mock_response("sb-q10"))),
            patch("sandbox.web.auto_link_launch", side_effect=lambda resp, **_kw: resp),
            patch.object(type(self.store), "record_sandbox_features", side_effect=RuntimeError("disk full")),
        ):
            stream_res = client.post("/api/sandboxes/stream", json={"mode": "standalone", "name": "q10-box"})
            self.assertEqual(stream_res.status_code, 200)
            events = [
                json.loads(line[6:])
                for line in stream_res.text.splitlines()
                if line.startswith("data: ")
            ]
            logs = [e["message"] for e in events if e["type"] == "log"]
            done = [e["response"] for e in events if e["type"] == "done"][0]
            self.assertFalse(done["launch_config_recorded"])
            self.assertIn("disk full", done["launch_config_warning"])
            self.assertTrue(any("launch configuration could not be saved" in msg for msg in logs))

            launch_res = client.post("/launch", json={"name": "q10-cli"})
            self.assertEqual(launch_res.status_code, 200)
            self.assertFalse(launch_res.json()["launch_config_recorded"])

        with patch("modal.Sandbox.from_id") as mock_from_id:
            snap_blocked = client.post("/api/sandboxes/sb-q10/snapshot", json={})
            self.assertEqual(snap_blocked.status_code, 409)
            mock_from_id.assert_not_called()

        # Verify local CLI path also warns rather than failing the already-launched sandbox.
        parser = create_parser()
        args = parser.parse_args(["--name", "cli-q10", "--no-ssh-config"])
        err = io.StringIO()
        with (
            patch("sandbox.main.launch_sandbox", return_value=(MagicMock(), _mock_response("sb-cli-q10"))),
            patch("sandbox.formatting.print_access_info"),
            patch.object(type(self.store), "record_sandbox_features", side_effect=RuntimeError("sqlite locked")),
            contextlib.redirect_stderr(err),
        ):
            run_sandbox_launch(args, parser=parser, repo_root=self.store.root_dir)
        self.assertIn("launch configuration could not be saved", err.getvalue().lower())


if __name__ == "__main__":
    unittest.main()
