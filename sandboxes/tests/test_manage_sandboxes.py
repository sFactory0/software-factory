"""Unit tests for Modal sandbox management script."""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from unittest import TestCase, main
from unittest.mock import MagicMock, patch

import modal

from sandbox.lifecycle import (
    clear_sandbox_metadata_cache,
    probe_sandbox_by_id,
    resolve_app_name,
    resolve_sandbox_connection_info,
)
from scripts.manage_sandboxes import (
    get_sandboxes,
    resolve_instance_name,
    terminate_sandboxes,
)
from scripts.manage_sandboxes import main as manage_main


class TestManageSandboxes(TestCase):
    def setUp(self):
        clear_sandbox_metadata_cache()

    def tearDown(self):
        clear_sandbox_metadata_cache()

    def test_resolve_instance_name_from_tags(self):
        sb = MagicMock()
        sb.get_tags.return_value = {"instance_name": "software-factory-custom"}
        name = resolve_instance_name(sb)
        self.assertEqual(name, "software-factory-custom")

    def test_resolve_instance_name_from_remote_control_log(self):
        sb = MagicMock()
        sb.get_tags.return_value = {}
        proc = MagicMock()
        proc.stdout.read.return_value = (
            'Instance name set to "software-factory-abc12345".\n'
            'Open https://antigravity.google.com and look for "software-factory-abc12345".\n'
        )
        sb.exec.return_value = proc

        name = resolve_instance_name(sb)
        self.assertEqual(name, "software-factory-abc12345")

    def test_resolve_instance_name_from_config_json(self):
        sb = MagicMock()
        sb.get_tags.return_value = {}

        def mock_exec(*args, **kwargs):
            proc = MagicMock()
            if "/tmp/agy-remote-control.log" in args:
                proc.stdout.read.return_value = "No match"
            elif "/root/.gemini/config/config.json" in args:
                proc.stdout.read.return_value = json.dumps({
                    "userSettings": {
                        "cliRemoteControlHostname": "software-factory-from-config"
                    }
                })
            else:
                proc.stdout.read.return_value = ""
            return proc

        sb.exec.side_effect = mock_exec

        name = resolve_instance_name(sb)
        self.assertEqual(name, "software-factory-from-config")

    def test_resolve_instance_name_from_env(self):
        sb = MagicMock()
        sb.get_tags.return_value = {}

        def mock_exec(*args, **kwargs):
            proc = MagicMock()
            if "printenv" in args:
                proc.stdout.read.return_value = "FOO=BAR\nSANDBOX_NAME=t3-antigravity-test-env\n"
            else:
                proc.stdout.read.return_value = ""
            return proc

        sb.exec.side_effect = mock_exec

        name = resolve_instance_name(sb)
        self.assertEqual(name, "t3-antigravity-test-env")

    def test_resolve_app_name_from_tags(self):
        sb = MagicMock()
        sb.get_tags.return_value = {"app_name": "resumed-sandbox"}
        app_name = resolve_app_name(sb)
        self.assertEqual(app_name, "resumed-sandbox")

    def test_resolve_app_name_from_env(self):
        sb = MagicMock()
        sb.get_tags.return_value = {}
        proc = MagicMock()
        proc.stdout.read.return_value = "resumed-snapshot-abc\n"
        sb.exec.return_value = proc

        app_name = resolve_app_name(sb, fallback="fallback-app")
        self.assertEqual(app_name, "resumed-snapshot-abc")

    def test_resolve_app_name_fallback(self):
        sb = MagicMock()
        sb.get_tags.return_value = {}
        sb.exec.side_effect = Exception("failed")

        app_name = resolve_app_name(sb, fallback="ap-12345")
        self.assertEqual(app_name, "ap-12345")

    def test_terminate_sandboxes_dry_run(self):
        results = terminate_sandboxes(["sb-1", "sb-2"], dry_run=True)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["status"], "dry-run")
        self.assertEqual(results[1]["status"], "dry-run")

    @patch("modal.Sandbox.from_id")
    def test_terminate_sandboxes_live(self, mock_from_id):
        mock_sb = MagicMock()
        mock_sb.poll.return_value = 137
        mock_from_id.return_value = mock_sb

        results = terminate_sandboxes(["sb-test-123"], dry_run=False)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["status"], "terminated")
        self.assertEqual(results[0]["exit_code"], 137)
        mock_sb.terminate.assert_called_once_with(wait=True)

    @patch("modal.App.lookup")
    @patch("modal.Sandbox.list")
    def test_get_sandboxes_running_and_stopped(self, mock_list, mock_app_lookup):
        mock_app = MagicMock()
        mock_app.app_id = "ap-123"
        mock_app_lookup.return_value = mock_app

        sb_running = MagicMock()
        sb_running.object_id = "sb-running"
        sb_running.poll.return_value = None
        sb_running.get_tags.return_value = {
            "name": "sf-active",
            "created_at": "2026-11-12T12:00:00Z",
            "timeout_secs": "79200",
        }

        # Configure tunnels
        mock_ssh_tunnel = MagicMock()
        mock_ssh_tunnel.tcp_socket = ("r479.modal.host", 36511)
        # T3 exposes its public URL; no pairing credential is minted at launch.
        mock_t3_tunnel = MagicMock()
        mock_t3_tunnel.url = "https://ta-01m6wzp5m0w6nvdxkf82b19hpv-3775-i9leqkuiv35e5ifa64rpynvkw.w.modal.host"
        sb_running.tunnels.return_value = {22: mock_ssh_tunnel, 3775: mock_t3_tunnel}

        sb_stopped = MagicMock()
        sb_stopped.object_id = "sb-stopped"
        sb_stopped.poll.return_value = 0

        mock_list.return_value = [sb_running, sb_stopped]

        results = get_sandboxes(app_name="software-factory")
        self.assertEqual(len(results), 2)
        self.assertTrue(results[0]["running"])
        self.assertEqual(results[0]["name"], "sf-active")
        self.assertEqual(
            results[0]["ssh_command"],
            "ssh -i ~/.ssh/modal-sandbox -o StrictHostKeyChecking=no -p 36511 root@r479.modal.host",
        )
        self.assertEqual(
            results[0]["ssh_config"],
            (
                "Host sf-active\n"
                "  HostName r479.modal.host\n"
                "  Port 36511\n"
                "  User root\n"
                "  IdentityFile ~/.ssh/modal-sandbox\n"
                "  StrictHostKeyChecking no\n"
                "  UserKnownHostsFile /dev/null\n"
            ),
        )
        self.assertEqual(
            results[0]["t3_pair_url"],
            "https://ta-01m6wzp5m0w6nvdxkf82b19hpv-3775-i9leqkuiv35e5ifa64rpynvkw.w.modal.host",
        )
        self.assertEqual(results[0]["created_at"], "2026-11-12T12:00:00Z")
        self.assertEqual(results[0]["timeout_secs"], 79200)
        self.assertFalse(results[1]["running"])
        self.assertIsNone(results[1]["ssh_command"])
        self.assertIsNone(results[1]["ssh_config"])
        self.assertIsNone(results[1]["t3_pair_url"])

    @patch("modal.Sandbox.list")
    def test_get_sandboxes_all_apps_includes_snapshots(self, mock_list):
        sb_repo = MagicMock()
        sb_repo.object_id = "sb-repo"
        sb_repo.poll.return_value = None
        sb_repo.get_tags.return_value = {"instance_name": "software-factory-123", "app_name": "software-factory"}

        sb_snap = MagicMock()
        sb_snap.object_id = "sb-snap"
        sb_snap.poll.return_value = None
        sb_snap.get_tags.return_value = {"instance_name": "resumed-snapshot-abc", "app_name": "resumed-snapshot"}

        mock_list.return_value = [sb_repo, sb_snap]

        results = get_sandboxes(all_apps=True)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["name"], "software-factory-123")
        self.assertEqual(results[0]["app_name"], "software-factory")
        self.assertEqual(results[1]["name"], "resumed-snapshot-abc")
        self.assertEqual(results[1]["app_name"], "resumed-snapshot")

    @patch("modal.Sandbox.list")
    def test_get_sandboxes_all_apps_stopped_uses_tagged_app_name(self, mock_list):
        # The spec mirrors a real Sandbox handle: the App id is only on _app_id.
        sb_stopped = MagicMock(spec=["object_id", "poll", "get_tags", "exec", "_app_id"])
        sb_stopped.object_id = "sb-resumed"
        sb_stopped.poll.return_value = 0
        sb_stopped._app_id = "ap-1"
        sb_stopped.get_tags.return_value = {"instance_name": "resumed-sandbox-abc", "app_name": "resumed-sandbox"}
        mock_list.return_value = [sb_stopped]

        results = get_sandboxes(all_apps=True)
        self.assertFalse(results[0]["running"])
        self.assertEqual(results[0]["app_name"], "resumed-sandbox")
        sb_stopped.exec.assert_not_called()

    @patch("modal.Sandbox.list")
    def test_get_sandboxes_all_apps_stopped_untagged_falls_back_to_app_id(self, mock_list):
        sb_stopped = MagicMock(spec=["object_id", "poll", "get_tags", "exec", "_app_id"])
        sb_stopped.object_id = "sb-untagged"
        sb_stopped.poll.return_value = 0
        sb_stopped._app_id = "ap-2"
        sb_stopped.get_tags.return_value = {"instance_name": "legacy-sandbox-xyz"}
        mock_list.return_value = [sb_stopped]

        results = get_sandboxes(all_apps=True)
        self.assertEqual(results[0]["app_name"], "ap-2")
        sb_stopped.exec.assert_not_called()

    def test_resolve_sandbox_connection_info_caching(self):
        sb = MagicMock()
        sb.object_id = "sb-cache-test"
        mock_ssh_tunnel = MagicMock()
        mock_ssh_tunnel.tcp_socket = ("r100.modal.host", 2222)
        mock_t3_tunnel = MagicMock()
        mock_t3_tunnel.url = "https://t3-cached.modal.host"
        sb.tunnels.return_value = {22: mock_ssh_tunnel, 3775: mock_t3_tunnel}

        cmd1, url1 = resolve_sandbox_connection_info(sb)
        self.assertEqual(cmd1, "ssh -i ~/.ssh/modal-sandbox -o StrictHostKeyChecking=no -p 2222 root@r100.modal.host")
        self.assertEqual(url1, "https://t3-cached.modal.host")
        self.assertEqual(sb.tunnels.call_count, 1)

        # Second call hits cache; sb.tunnels is NOT called again
        cmd2, url2 = resolve_sandbox_connection_info(sb)
        self.assertEqual(cmd2, cmd1)
        self.assertEqual(url2, url1)
        self.assertEqual(sb.tunnels.call_count, 1)

        # After clearing cache, sb.tunnels is called again
        clear_sandbox_metadata_cache(sb.object_id)
        cmd3, url3 = resolve_sandbox_connection_info(sb)
        self.assertEqual(cmd3, cmd1)
        self.assertEqual(sb.tunnels.call_count, 2)

    def test_resolve_sandbox_connection_info_fallback(self):
        sb = MagicMock()
        sb.object_id = "sb-no-tunnels"
        sb.tunnels.return_value = {}

        cmd, url = resolve_sandbox_connection_info(sb)
        self.assertEqual(cmd, "modal shell sb-no-tunnels")
        self.assertIsNone(url)


PROFILES = {
    "alpha": {"token_id": "ak-alpha", "token_secret": "as-alpha"},
    "beta": {"token_id": "ak-beta", "token_secret": "as-beta"},
}


class _FakeClient:
    def __init__(self, token_id):
        self.token_id = token_id


def _not_found():
    return modal.exception.NotFoundError("Sandbox not found")


def _run_probe(profiles, outcomes, client_errors=None):
    """Runs the probe with fake clients; outcomes maps a token_id to a poll() result or an exception."""
    client_errors = client_errors or {}

    def from_credentials(token_id, token_secret):
        if token_id in client_errors:
            raise client_errors[token_id]
        return _FakeClient(token_id)

    handles = {}

    def from_id(sandbox_id, client):
        handle = MagicMock()
        outcome = outcomes[client.token_id]
        if isinstance(outcome, BaseException):
            handle.poll.side_effect = outcome
        else:
            handle.poll.return_value = outcome
        handles[client.token_id] = handle
        return handle

    with patch("sandbox.lifecycle.load_profiles_config", return_value=profiles), \
            patch("modal.Client.from_credentials", side_effect=from_credentials) as creds, \
            patch("modal.Client.from_env") as from_env, \
            patch("modal.Sandbox.from_id", side_effect=from_id):
        result = probe_sandbox_by_id("sb-probe-1")
    return result, {"handles": handles, "from_credentials": creds, "from_env": from_env}


class TestProbeSandboxById(TestCase):
    def test_running_in_owning_profile_is_found(self):
        result, m = _run_probe(PROFILES, {"ak-alpha": None, "ak-beta": _not_found()})
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["owner_profile"], "alpha")
        self.assertEqual(result["creator"], "unresolved")
        self.assertEqual(result["profiles"][0], {"profile": "alpha", "outcome": "running", "exit_code": None})
        self.assertEqual(result["profiles"][1], {"profile": "beta", "outcome": "not_found"})
        m["handles"]["ak-alpha"].terminate.assert_not_called()
        m["handles"]["ak-beta"].terminate.assert_not_called()
        m["from_env"].assert_not_called()

    def test_exited_sandbox_reports_its_exit_code(self):
        result, _ = _run_probe(PROFILES, {"ak-alpha": 137, "ak-beta": _not_found()})
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["owner_profile"], "alpha")
        self.assertEqual(result["profiles"][0], {"profile": "alpha", "outcome": "exited", "exit_code": 137})

    def test_not_found_in_every_profile_is_absent(self):
        result, _ = _run_probe(PROFILES, {"ak-alpha": _not_found(), "ak-beta": _not_found()})
        self.assertEqual(result["status"], "absent")
        self.assertIsNone(result["owner_profile"])
        self.assertIsNone(result["creator"])

    def test_not_found_raised_by_the_lookup_itself_is_absent(self):
        # modal 1.6.4 performs the server lookup inside from_id, so NotFound can surface there.
        with patch("sandbox.lifecycle.load_profiles_config", return_value=PROFILES), \
                patch("modal.Client.from_credentials", side_effect=lambda token_id, secret: _FakeClient(token_id)), \
                patch("modal.Sandbox.from_id", side_effect=_not_found()):
            result = probe_sandbox_by_id("sb-probe-1")
        self.assertEqual(result["status"], "absent")

    def test_generic_error_in_one_profile_makes_result_inconclusive_not_absent(self):
        result, _ = _run_probe(PROFILES, {"ak-alpha": _not_found(), "ak-beta": RuntimeError("auth unavailable")})
        self.assertEqual(result["status"], "inconclusive")
        self.assertIsNone(result["owner_profile"])
        self.assertEqual(result["profiles"][1]["outcome"], "inconclusive")
        self.assertIn("auth unavailable", result["profiles"][1]["error"])

    def test_empty_profile_listing_is_inconclusive_and_never_uses_the_environment(self):
        result, m = _run_probe({}, {})
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["profiles"], [{"profile": None, "outcome": "inconclusive", "error": "no configured profiles"}])
        m["from_credentials"].assert_not_called()
        m["from_env"].assert_not_called()

    def test_profile_without_secret_is_inconclusive_with_no_from_env_fallback(self):
        profiles = {"alpha": {"token_id": "ak-alpha"}, "beta": PROFILES["beta"]}
        result, m = _run_probe(profiles, {"ak-beta": _not_found()})
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(
            result["profiles"][0],
            {"profile": "alpha", "outcome": "inconclusive", "error": "no credentials"},
        )
        m["from_credentials"].assert_called_once_with("ak-beta", "as-beta")
        m["from_env"].assert_not_called()

    def test_failing_profile_client_is_reported_not_dropped(self):
        result, m = _run_probe(
            PROFILES,
            {"ak-beta": None},
            client_errors={"ak-alpha": RuntimeError("bad token")},
        )
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["owner_profile"], "beta")
        self.assertEqual([p["profile"] for p in result["profiles"]], ["alpha", "beta"])
        self.assertEqual(result["profiles"][0]["outcome"], "inconclusive")
        self.assertIn("bad token", result["profiles"][0]["error"])
        m["from_env"].assert_not_called()

    def test_failing_profile_client_without_a_hit_is_inconclusive(self):
        result, _ = _run_probe(
            PROFILES,
            {"ak-beta": _not_found()},
            client_errors={"ak-alpha": RuntimeError("bad token")},
        )
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["profiles"][0]["outcome"], "inconclusive")


class TestCheckFlag(TestCase):
    def test_check_prints_json_and_never_lists_sandboxes(self):
        report = {"id": "sb-probe-1", "status": "absent", "owner_profile": None, "creator": None, "profiles": []}
        out = io.StringIO()
        with patch("sys.argv", ["manage_sandboxes.py", "--check", "sb-probe-1"]), \
                patch("scripts.manage_sandboxes.probe_sandbox_by_id", return_value=report) as probe, \
                patch("scripts.manage_sandboxes.get_sandboxes") as listing, \
                redirect_stdout(out):
            code = manage_main()
        self.assertEqual(code, 0)
        probe.assert_called_once_with("sb-probe-1")
        listing.assert_not_called()
        self.assertEqual(json.loads(out.getvalue())["status"], "absent")

    def test_inconclusive_check_exits_2(self):
        report = {"id": "sb-probe-1", "status": "inconclusive", "owner_profile": None, "creator": None, "profiles": []}
        with patch("sys.argv", ["manage_sandboxes.py", "--check", "sb-probe-1"]), \
                patch("scripts.manage_sandboxes.probe_sandbox_by_id", return_value=report), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(manage_main(), 2)

    def test_check_rejects_terminate_and_keep(self):
        with patch("sys.argv", ["manage_sandboxes.py", "--check", "sb-1", "--terminate", "sb-1"]), \
                patch("scripts.manage_sandboxes.probe_sandbox_by_id") as probe, \
                redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                manage_main()
        self.assertEqual(ctx.exception.code, 2)
        probe.assert_not_called()


def _sb(object_id):
    return {"id": object_id, "name": None, "running": True, "exit_code": None, "profile": "alpha", "app_name": "x"}


def _run_cli(argv, *listings, terminated=()):
    """Runs the CLI with the listing queries and termination stubbed; returns (stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with patch("sys.argv", ["manage_sandboxes.py", *argv]), \
            patch("scripts.manage_sandboxes.get_sandboxes", side_effect=list(listings) or [[]]), \
            patch("scripts.manage_sandboxes.terminate_sandboxes", return_value=list(terminated)), \
            redirect_stdout(out), redirect_stderr(err):
        manage_main()
    return out.getvalue(), err.getvalue()


def _run_listing_with_failed_app_lookup(argv):
    """Runs the real listing query with every App lookup failing; returns (stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with patch("sys.argv", ["manage_sandboxes.py", *argv]), \
            patch("sandbox.lifecycle.get_active_profile_name", return_value="alpha"), \
            patch("sandbox.lifecycle.get_client_for_profile", return_value=MagicMock()), \
            patch("modal.App.lookup", side_effect=RuntimeError("App not found")), \
            redirect_stdout(out), redirect_stderr(err):
        manage_main()
    return out.getvalue(), err.getvalue()


class TestListingScope(TestCase):
    def test_default_text_listing_names_the_app_and_excludes_other_apps(self):
        out, err = _run_cli(["--list"], [_sb("sb-a")])
        self.assertIn("Scope: App 'software-factory' only; sandboxes under other Apps are excluded.", out)
        self.assertIn("--all-apps to list every App", out)
        self.assertEqual(err, "")

    def test_all_apps_text_listing_names_the_environment_wide_scope(self):
        out, _ = _run_cli(["--list", "--all-apps"], [_sb("sb-a")])
        self.assertIn("Scope: all Apps in this environment (--all-apps)", out)
        self.assertNotIn("excluded", out)

    def test_terminate_fallback_that_widens_to_all_apps_says_so(self):
        out, _ = _run_cli(
            ["--terminate", "sb-other"], [], [_sb("sb-other")],
            terminated=[{"id": "sb-other", "status": "terminated"}],
        )
        self.assertIn("widened because the --terminate/--keep targets are not under App 'software-factory'", out)

    def test_failed_app_lookup_is_named_in_the_text_listing(self):
        out, err = _run_listing_with_failed_app_lookup(["--list"])
        self.assertIn("Warning: App 'software-factory' lookup failed for profile 'alpha' (App not found)", out)
        self.assertIn("its sandboxes are missing from this listing", out)
        self.assertEqual(err, "")

    def test_json_listing_stays_a_bare_list_and_is_quiet_without_a_failure(self):
        out, err = _run_cli(["--json", "--all-apps"], [_sb("sb-a")])
        self.assertEqual(json.loads(out), [_sb("sb-a")])
        self.assertEqual(err, "")

    def test_json_listing_stays_a_bare_list_and_reports_a_failed_lookup_on_stderr_only(self):
        out, err = _run_listing_with_failed_app_lookup(["--json"])
        self.assertEqual(json.loads(out), [])
        self.assertIn("lookup failed for profile 'alpha'", err)
        self.assertNotIn("Scope:", err)


if __name__ == "__main__":
    main()
