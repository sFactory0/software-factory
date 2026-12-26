"""Subsystem tests for Modal Sandbox runner and configuration."""

import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import ANY, MagicMock, patch
import pytest

pytestmark = pytest.mark.slow_sandbox


class TestSnapshotCliArgsAndValidation(unittest.TestCase):
    def _main(self, *argv):
        """Runs the real sandbox.main.main in this process and returns its exit code and streams.

        The validation checks run the same parser and validation without starting an interpreter for each one.
        """
        from sandbox.main import main

        out, err = io.StringIO(), io.StringIO()
        code = 0
        with patch.object(sys, "argv", ["main.py", *argv]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                main()
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        return SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())

    def test_parser_parses_snapshot_args(self):
        from sandbox.main import create_parser

        parser = create_parser()
        args = parser.parse_args(["--snapshot", "sb-12345"])
        self.assertEqual(args.snapshot, "sb-12345")
        self.assertEqual(args.snapshot_ttl, 30)
        self.assertFalse(args.terminate)

        args_custom = parser.parse_args(["--snapshot", "sb-999", "--snapshot-ttl", "14", "--terminate"])
        self.assertEqual(args_custom.snapshot, "sb-999")
        self.assertEqual(args_custom.snapshot_ttl, 14)
        self.assertTrue(args_custom.terminate)

    def test_parser_parses_from_snapshot_with_name(self):
        from sandbox.main import create_parser

        parser = create_parser()
        args = parser.parse_args(["--from-snapshot", "im-12345", "--name", "my-app"])
        self.assertEqual(args.from_snapshot, "im-12345")
        self.assertEqual(args.name, "my-app")
        self.assertIsNone(args.repo)

    def test_from_snapshot_without_secret_requires_name(self):
        res = self._main("--from-snapshot", "im-12345")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("--name is required when launching from a snapshot without -r/--repo", res.stderr)

    def test_snapshot_mutual_exclusion_with_from_snapshot(self):
        res = self._main("--snapshot", "sb-123", "--from-snapshot", "im-456")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("cannot be used together", res.stderr.lower())

    def test_snapshot_mutual_exclusion_with_repo(self):
        res = self._main("--snapshot", "sb-123", "-r", "dummy")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("cannot be used with -r/--repo", res.stderr)

    def test_snapshot_mutual_exclusion_with_name(self):
        res = self._main("--snapshot", "sb-123", "--name", "my-app")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("cannot be used with --name", res.stderr)

    def test_snapshot_mutual_exclusion_with_launch_flags(self):
        for flag in [["--vm"], ["--memory", "2"], ["--no-cloudflare"], ["--github-branch", "feat"], ["--react-native"]]:
            res = self._main("--snapshot", "sb-123", *flag)
            self.assertNotEqual(res.returncode, 0, f"Expected {flag} to fail with --snapshot")
            self.assertIn(f"--snapshot cannot be used with", res.stderr)

    def test_terminate_without_snapshot_fails(self):
        res = self._main("--terminate", "-r", "dummy")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("--terminate can only be used with --snapshot", res.stderr)

    def test_snapshot_ttl_without_snapshot_fails(self):
        res = self._main("--snapshot-ttl", "10", "-r", "dummy")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("--snapshot-ttl can only be used with --snapshot", res.stderr)

    def test_snapshot_ttl_invalid_value_fails(self):
        res = self._main("--snapshot", "sb-123", "--snapshot-ttl", "0")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("--snapshot-ttl must be a positive integer", res.stderr)


@patch("sandbox.snapshots.record_snapshot")
class TestSnapshotRunnerExecution(unittest.TestCase):
    """Tests for capture_snapshot / capture_sandbox_snapshot execution paths.

    The class-level patch on record_snapshot prevents any test in this class
    from accidentally writing fixture image IDs into the live modal.Dict registry.
    """

    def setUp(self):
        from sandbox.apps._features import SandboxFeatures
        from sandbox.apps._store import get_default_store
        from sandbox.launch_options import SandboxLaunchConfiguration

        store = get_default_store()
        for sid, is_vm in (
            ("sb-test-123", False),
            ("sb-vm-123", True),
            ("sb-999", False),
            ("sb-restored", False),
            ("sb-without-t3", False),
            ("sb-source", False),
            ("sb-owned", False),
        ):
            store.record_sandbox_features(
                SandboxFeatures(
                    sandbox_id=sid,
                    sandbox_name=sid,
                    vm=is_vm,
                    launch_config=SandboxLaunchConfiguration(
                        vm=is_vm,
                        memory=1 if is_vm else None,
                        modal=False,
                        sops=False,
                        react_native=False,
                        metro_port=8081,
                        no_cloudflare=False,
                        xfce=False,
                        xfce_port=3000,
                        xfce_password=None,
                        testing=False,
                        repo=None,
                        github_branch=None,
                    ),
                )
            )
        # Discovery without a profile reads every configured profile; keep these tests off real profiles.
        no_profiles = patch("sandbox.profiles.get_all_clients", return_value={})
        no_profiles.start()
        self.addCleanup(no_profiles.stop)

    @patch("modal.Sandbox.from_id")
    def test_capture_snapshot_invokes_sync_and_snapshot_filesystem(self, mock_from_id, mock_record):
        import io
        import contextlib
        from unittest.mock import MagicMock
        from sandbox.main import capture_snapshot

        mock_sandbox = MagicMock()
        mock_from_id.return_value = mock_sandbox

        mock_sync_proc = MagicMock()
        mock_sync_proc.wait.return_value = 0
        mock_vm_proc = MagicMock()
        mock_vm_proc.wait.return_value = 1  # not VM

        def mock_exec(*args, **kwargs):
            if args and args[0] == "sync":
                return mock_sync_proc
            return mock_vm_proc

        mock_sandbox.exec.side_effect = mock_exec

        mock_image = MagicMock()
        mock_image.object_id = "im-snap-999"
        mock_sandbox.snapshot_filesystem.return_value = mock_image

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            image_id = capture_snapshot("sb-test-123", ttl_days=10, terminate=False)

        self.assertEqual(image_id, "im-snap-999")
        mock_from_id.assert_called_once_with("sb-test-123")
        mock_sandbox.exec.assert_any_call("sync")
        mock_sync_proc.wait.assert_called_once()
        mock_sandbox.snapshot_filesystem.assert_called_once_with(timeout=180, ttl=864000)
        mock_sandbox.terminate.assert_not_called()

        output = buf.getvalue()
        self.assertIn("im-snap-999", output)
        self.assertIn("--from-snapshot im-snap-999", output)
        self.assertIn("10 days (864000s)", output)

    @patch("modal.Sandbox.from_id")
    def test_capture_snapshot_respects_terminate(self, mock_from_id, mock_record):
        import io
        import contextlib
        from unittest.mock import MagicMock
        from sandbox.main import capture_snapshot

        mock_sandbox = MagicMock()
        mock_from_id.return_value = mock_sandbox
        mock_sync_proc = MagicMock()
        mock_sync_proc.wait.return_value = 0
        mock_vm_proc = MagicMock()
        mock_vm_proc.wait.return_value = 1
        mock_sandbox.exec.side_effect = lambda *args, **kwargs: mock_sync_proc if args and args[0] == "sync" else mock_vm_proc

        mock_image = MagicMock()
        mock_image.object_id = "im-snap-terminate"
        mock_sandbox.snapshot_filesystem.return_value = mock_image

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            image_id = capture_snapshot("sb-test-123", ttl_days=30, terminate=True)

        self.assertEqual(image_id, "im-snap-terminate")
        mock_sandbox.terminate.assert_called_once()
        output = buf.getvalue()
        self.assertIn("Terminating sandbox sb-test-123", output)

    @patch("modal.Sandbox.from_id")
    def test_capture_snapshot_vm_notice(self, mock_from_id, mock_record):
        import io
        import contextlib
        from unittest.mock import MagicMock
        from sandbox.main import capture_snapshot

        mock_sandbox = MagicMock()
        mock_from_id.return_value = mock_sandbox
        mock_sync_proc = MagicMock()
        mock_sync_proc.wait.return_value = 0
        mock_sandbox.exec.return_value = mock_sync_proc

        mock_image = MagicMock()
        mock_image.object_id = "im-snap-vm"
        mock_sandbox.snapshot_filesystem.return_value = mock_image

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            capture_snapshot("sb-vm-123", ttl_days=30)

        output = buf.getvalue()
        self.assertIn("VM Sandbox detected", output)
        self.assertIn("Docker daemon storage", output)
        self.assertIn("--vm", output)

    @patch("sandbox.profiles.get_profile_status", new=MagicMock(return_value=SimpleNamespace(outcome="ok")))
    @patch("modal.Sandbox.from_id")
    def test_capture_without_profile_discovers_owning_profile_with_or_without_echo(self, mock_from_id, mock_record):
        from sandbox.snapshots import capture_sandbox_snapshot

        for echo in (True, False):
            with self.subTest(echo=echo):
                owner, sandbox = MagicMock(name="owner-client"), MagicMock(name="sandbox")
                sandbox.exec.return_value.wait.return_value = 1
                sandbox.snapshot_filesystem.return_value.object_id = "im-owned"

                def from_id(sandbox_id, client=None):
                    if client is not owner:
                        raise LookupError(f"{sandbox_id} is not visible to this profile")
                    return sandbox

                mock_from_id.side_effect = from_id
                clients = {"other": MagicMock(name="other-client"), "owner": owner}
                with patch("sandbox.profiles.get_all_clients", return_value=clients), contextlib.redirect_stdout(io.StringIO()):
                    result = capture_sandbox_snapshot("sb-owned", echo=echo)

                self.assertEqual(result.image_id, "im-owned")
                self.assertEqual(mock_record.call_args.kwargs["profile"], "owner")
                mock_from_id.assert_any_call("sb-owned", client=owner)
                sandbox.snapshot_filesystem.assert_called_once()

    @patch("sandbox.profiles.get_profile_status", new=MagicMock(return_value=SimpleNamespace(outcome="unknown")))
    @patch("modal.Sandbox.from_id")
    def test_capture_snapshot_records_in_registry(self, mock_from_id, mock_record):
        from unittest.mock import MagicMock
        from sandbox.snapshots import capture_sandbox_snapshot

        mock_sb = MagicMock()
        mock_sb.get_tags.return_value = {"instance_name": "resumed-original-deadbeef"}
        mock_sb.tunnels.side_effect = RuntimeError("tunnel metadata unavailable")
        mock_from_id.return_value = mock_sb
        mock_sync, mock_vm = MagicMock(wait=MagicMock(return_value=0)), MagicMock(wait=MagicMock(return_value=1))
        mock_vm.wait.side_effect = RuntimeError("probe unavailable")
        mock_repo = MagicMock(wait=MagicMock(return_value=0))
        mock_repo.stdout.read.return_value = "sFactory0/software-factory"
        mock_sb.exec.side_effect = lambda *a, **kw: (
            mock_sync if a and a[0] == "sync" else mock_repo if a[:2] == ("printenv", "GH_REPO") else mock_vm
        )
        mock_sb.snapshot_filesystem.return_value = MagicMock(object_id="im-catalog-123")
        mock_record.return_value = {"image_id": "im-catalog-123", "name": "custom-name"}

        res = capture_sandbox_snapshot("sb-999", ttl_days=15, name="custom-name", profile="test-prof")
        self.assertEqual(res.image_id, "im-catalog-123")
        self.assertEqual(res.name, "custom-name")
        from sandbox.launch_options import SandboxLaunchConfiguration

        mock_record.assert_called_once_with(
            image_id="im-catalog-123",
            sandbox_id="sb-999",
            source_sandbox_name="resumed-original-deadbeef",
            repository="software-factory",
            repository_owner="sfactory0",
            name="custom-name",
            ttl_days=15,
            is_vm=False,
            profile=None,
            store_name="sandbox-snapshots",
            has_t3=None,
            launch_config=SandboxLaunchConfiguration(
                vm=False,
                memory=None,
                modal=False,
                sops=False,
                react_native=False,
                metro_port=8081,
                no_cloudflare=False,
                xfce=False,
                xfce_port=3000,
                xfce_password=None,
                testing=False,
                repo=None,
                github_branch=None,
            ),
        )

    @patch("sandbox.snapshots._get_modal_dict", return_value=None)
    def test_snapshot_repository_is_optional_for_legacy_records(self, _mock_dict, _mock_record):
        from sandbox.snapshots import snapshot_repository
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            registry = Path(directory) / "legacy.json"
            with patch("sandbox.snapshots.LOCAL_REGISTRY_FILE", registry):
                registry.write_text(json.dumps({
                    "im-current": {"image_id": "im-current", "repository": "owner/software-factory"},
                    "im-legacy": {"image_id": "im-legacy"},
                }))

                self.assertEqual(snapshot_repository("im-current"), "software-factory")
                self.assertIsNone(snapshot_repository("im-legacy"))

    @patch("modal.Sandbox.from_id")
    def test_capture_snapshot_reads_repository_tag_from_restored_sandbox(self, mock_from_id, mock_record):
        from sandbox.snapshots import capture_sandbox_snapshot

        mock_sb = mock_from_id.return_value
        mock_sb.get_tags.return_value = {"instance_name": "box-1", "repository": "software-factory"}
        mock_sb.exec.side_effect = lambda *a, **kw: MagicMock(wait=MagicMock(return_value=0 if a and a[0] == "sync" else 1))
        mock_sb.snapshot_filesystem.return_value = MagicMock(object_id="im-resumed-2")

        capture_sandbox_snapshot("sb-restored", client=MagicMock())

        self.assertEqual(mock_record.call_args.kwargs["repository"], "software-factory")

    @patch("modal.Sandbox.from_id")
    def test_capture_snapshot_checks_t3_binary_even_when_tunnel_is_declared(self, mock_from_id, mock_record):
        from sandbox.snapshots import capture_sandbox_snapshot

        mock_sb = mock_from_id.return_value
        mock_sb.tunnels.return_value = {3775: MagicMock()}
        mock_sb.exec.side_effect = lambda *args, **kwargs: MagicMock(
            wait=MagicMock(return_value=0 if args and args[0] == "sync" else 1),
        )
        mock_sb.snapshot_filesystem.return_value.object_id = "im-without-t3"

        capture_sandbox_snapshot("sb-without-t3", client=MagicMock())

        self.assertFalse(mock_record.call_args.kwargs["has_t3"])

    @patch("sandbox.lifecycle.resolve_instance_name", side_effect=RuntimeError("metadata unavailable"))
    @patch("modal.Sandbox.from_id")
    def test_capture_snapshot_survives_unavailable_source_name(self, mock_from_id, mock_resolve, mock_record):
        from sandbox.snapshots import capture_sandbox_snapshot

        mock_sb = mock_from_id.return_value
        mock_sb.exec.return_value.wait.return_value = 1
        mock_sb.exec.return_value.stdout.read.return_value = ""
        mock_sb.snapshot_filesystem.return_value.object_id = "im-without-source-name"
        mock_record.return_value = {"name": "custom-label"}

        result = capture_sandbox_snapshot("sb-source", name="custom-label", client=MagicMock())

        self.assertEqual(result.image_id, "im-without-source-name")
        self.assertEqual(result.name, "custom-label")
        self.assertIsNone(mock_record.call_args.kwargs["source_sandbox_name"])

    @patch("modal.Sandbox.create")
    @patch("modal.App.lookup")
    @patch("modal.Image.from_id")
    @patch("sandbox.main.build_sandbox_image")
    @patch("sandbox.main.load_ssh_pub_key", return_value="ssh-rsa dummy")
    def test_restore_from_snapshot_configuration(
        self,
        mock_load_pubkey,
        mock_build_image,
        mock_image_from_id,
        mock_app_lookup,
        mock_sandbox_create,
        mock_record,
    ):
        from unittest.mock import MagicMock
        from sandbox.main import create_parser, run_sandbox_launch

        mock_image = MagicMock()
        mock_image_from_id.return_value = mock_image
        mock_sandbox = MagicMock()
        mock_sandbox.object_id = "sb-restored-1"
        mock_sandbox.tunnels.return_value = {}
        mock_sandbox_create.return_value = mock_sandbox

        parser = create_parser()
        args = parser.parse_args(["--from-snapshot", "im-snap-123", "--name", "my-restored-app"])

        with patch(
            "sandbox.snapshots.get_snapshot",
            return_value={
                "image_id": "im-snap-123",
                "software_factory_commit": "a" * 40,
                "software_factory_dirty": "1",
                "launch_config": {
                    "vm": False, "memory": None, "modal": False, "sops": False,
                    "react_native": False, "metro_port": 8081, "no_cloudflare": False,
                    "xfce": False, "xfce_port": 3000, "xfce_password": None,
                    "testing": False, "repo": None, "github_branch": None,
                },
            },
        ):
            run_sandbox_launch(args)

        mock_build_image.assert_not_called()
        mock_image_from_id.assert_called_once_with("im-snap-123")
        mock_app_lookup.assert_called_once_with("my-restored-app", create_if_missing=True)

        call_kwargs = mock_sandbox_create.call_args.kwargs
        self.assertEqual(call_kwargs["image"], mock_image)
        self.assertEqual(call_kwargs["env"]["RESUME_SNAPSHOT"], "1")
        self.assertEqual(call_kwargs["env"]["SOFTWARE_FACTORY_COMMIT"], "a" * 40)
        self.assertEqual(call_kwargs["env"]["SOFTWARE_FACTORY_COMMIT_SHORT"], "aaaaaaa")
        self.assertEqual(call_kwargs["env"]["SOFTWARE_FACTORY_DIRTY"], "1")
        self.assertEqual(call_kwargs["tags"]["software_factory_commit"], "a" * 40)
        self.assertEqual(call_kwargs["tags"]["software_factory_dirty"], "1")
        self.assertTrue(call_kwargs["name"].startswith("my-restored-app-"))
        self.assertEqual(call_kwargs["env"]["APP_NAME"], call_kwargs["name"])
        self.assertEqual(call_kwargs["env"]["MODAL_APP_NAME"], "my-restored-app")

    @patch("modal.Sandbox.create")
    @patch("modal.App.lookup")
    @patch("modal.Image.from_id")
    @patch("sandbox.main.build_sandbox_image")
    @patch("sandbox.main.load_ssh_pub_key", return_value="ssh-rsa dummy")
    def test_restore_from_snapshot_with_repo(
        self,
        mock_load_pubkey,
        mock_build_image,
        mock_image_from_id,
        mock_app_lookup,
        mock_sandbox_create,
        mock_record,
    ):
        from unittest.mock import MagicMock
        from sandbox.main import create_parser, run_sandbox_launch
        import tempfile

        mock_image = MagicMock()
        mock_image_from_id.return_value = mock_image

        mock_sandbox = MagicMock()
        mock_sandbox.object_id = "sb-restored-repo"
        mock_sandbox.tunnels.return_value = {}
        mock_sandbox_create.return_value = mock_sandbox

        with tempfile.TemporaryDirectory() as tmp_secrets:
            dotenv_file = Path(tmp_secrets) / ".env"
            dotenv_file.write_text("GH_TOKEN=dummy\nGH_ORG_NAME=sFactory0\n")

            parser = create_parser()
            args = parser.parse_args(["--from-snapshot", "im-snap-456", "-r", "my-repo"])

            with patch(
                "sandbox.snapshots.get_snapshot",
                return_value={
                    "image_id": "im-snap-456",
                    "launch_config": {
                        "vm": False, "memory": None, "modal": False, "sops": False,
                        "react_native": False, "metro_port": 8081, "no_cloudflare": False,
                        "xfce": False, "xfce_port": 3000, "xfce_password": None,
                        "testing": False, "repo": "my-repo", "github_branch": "main",
                    },
                },
            ):
                run_sandbox_launch(args, repo_root=Path(tmp_secrets))

        mock_build_image.assert_not_called()
        mock_image_from_id.assert_called_once_with("im-snap-456")
        mock_image.add_local_file.assert_not_called()
        mock_app_lookup.assert_called_once_with("my-repo", create_if_missing=True)
        call_kwargs = mock_sandbox_create.call_args.kwargs
        self.assertEqual(call_kwargs["image"], mock_image)
        self.assertEqual(call_kwargs["env"]["RESUME_SNAPSHOT"], "1")
        self.assertTrue(call_kwargs["name"].startswith("my-repo-"))
        self.assertEqual(call_kwargs["env"]["APP_NAME"], call_kwargs["name"])
        self.assertEqual(call_kwargs["env"]["MODAL_APP_NAME"], "my-repo")
