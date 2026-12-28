"""Remote ADMIN_TOKEN read: the real command text runs through a real ``sh`` against a temp ``.env``.

No SSH and no network: ``run`` is replaced by a function that executes the remote command with
``sh -c`` locally, exactly as the remote login shell would, so a command that stops working on
a real shell fails these tests.
"""

from __future__ import annotations

import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from sandbox import _remote_token as rt
from sandbox._infra_helpers import VpsSshConfig
from sandbox._remote_token import (
    EMPTY, FOUND, NO_FILE, NO_LINE, REMOTE_ERROR, UNREACHABLE, extract_token, read_remote_admin_token,
)
import pytest

pytestmark = pytest.mark.slow_sandbox

SECRET = "tok-abc123=def/ghi+jkl"


def _local_sh(cmd, **kwargs):
    """Stand-in for ``subprocess.run(ssh ...)``: run the remote command text (last argv item) in ``sh``."""
    return subprocess.run(["sh", "-c", cmd[-1]], capture_output=True, text=True, timeout=10, check=False)


class RemoteTokenShellTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "resource plane"  # a space: the path must be quoted
        self.dir.mkdir()
        self.config = VpsSshConfig(host="h.example", key_path=Path("/nonexistent"), remote_dir=str(self.dir))

    def read(self, text: bytes | None):
        env = self.dir / ".env"
        if text is not None:
            env.write_bytes(text)
        with patch.dict("os.environ", {"FACTORY_DEPLOYMENT_REMOTE_LOCK": ""}):
            return read_remote_admin_token(self.config, run=_local_sh)

    def assertToken(self, text: bytes, expected: str = SECRET):
        result = self.read(text)
        self.assertEqual((result.status, result.token), (FOUND, expected), result.reason)

    def test_double_quoted(self):
        self.assertToken(f'A=1\nADMIN_TOKEN="{SECRET}"\nB=2\n'.encode())

    def test_unquoted(self):
        self.assertToken(f"ADMIN_TOKEN={SECRET}\n".encode())

    def test_single_quoted(self):
        self.assertToken(f"ADMIN_TOKEN='{SECRET}'\n".encode())

    def test_crlf_line_endings(self):
        self.assertToken(f'A=1\r\nADMIN_TOKEN="{SECRET}"\r\nB=2\r\n'.encode())
        self.assertToken(f"ADMIN_TOKEN={SECRET}\r\n".encode())

    def test_value_containing_equals_signs(self):
        self.assertToken(b"ADMIN_TOKEN=a=b==c=\n", "a=b==c=")

    def test_export_form_and_leading_whitespace(self):
        self.assertToken(f"export ADMIN_TOKEN={SECRET}\n".encode())
        self.assertToken(f"  ADMIN_TOKEN = {SECRET} \n".encode())

    def test_no_trailing_newline(self):
        self.assertToken(f"ADMIN_TOKEN={SECRET}".encode())

    def test_last_assignment_wins_and_lookalike_keys_are_ignored(self):
        self.assertToken(b"ADMIN_TOKEN_OLD=nope\nXADMIN_TOKEN=nope\nADMIN_TOKEN=old\nADMIN_TOKEN=new\n", "new")

    def test_missing_file(self):
        result = self.read(None)
        self.assertEqual(result.status, NO_FILE)
        self.assertIn("does not exist", result.reason)
        self.assertIn(".env", result.reason)

    def test_missing_line(self):
        result = self.read(b"POSTGRES_PASSWORD=x\n# ADMIN_TOKEN=commented\n")
        self.assertEqual(result.status, NO_LINE)
        self.assertIn("no ADMIN_TOKEN= line", result.reason)

    def test_empty_value(self):
        for body in (b"ADMIN_TOKEN=\n", b'ADMIN_TOKEN=""\n', b"ADMIN_TOKEN=''\r\n", b"ADMIN_TOKEN=   \n"):
            result = self.read(body)
            self.assertEqual(result.status, EMPTY, body)
            self.assertIn("is empty", result.reason)
            self.assertIsNone(result.token)

    def test_unreadable_file_is_a_remote_error_with_exit_status(self):
        # The remote read fails with a non-zero status when the file cannot be read. File modes cannot produce that
        # failure for root, which reads any file, so the failing read is supplied at the command's exit status.
        def unreadable(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="cat: .env: Permission denied")

        result = read_remote_admin_token(self.config, run=unreadable)
        self.assertEqual(result.status, REMOTE_ERROR)
        self.assertIn("exit status", result.reason)

    def test_hostile_path_is_quoted(self):
        cfg = VpsSshConfig(host="h", key_path=Path("/k"), remote_dir="/tmp/a'b; touch pwned #")
        result = read_remote_admin_token(cfg, run=_local_sh)
        self.assertEqual(result.status, NO_FILE)
        self.assertFalse(Path("pwned").exists())


class RemoteTokenFailureTests(unittest.TestCase):
    config = VpsSshConfig(host="h.example", key_path=Path("/k"), user="root", port=2222)

    def run_with(self, **kw):
        def fake(cmd, **kwargs):
            if "raises" in kw:
                raise kw["raises"]
            return subprocess.CompletedProcess(cmd, kw["rc"], stdout=kw.get("out", ""), stderr=kw.get("err", ""))
        return read_remote_admin_token(self.config, timeout=3, run=fake)

    def test_ssh_failure_reports_status_and_short_stderr_tail(self):
        err = "Warning: noise\n" * 40 + "ssh: connect to host h.example port 2222: Connection refused"
        result = self.run_with(rc=255, err=err)
        self.assertEqual(result.status, UNREACHABLE)
        self.assertIn("cannot connect to root@h.example:2222", result.reason)
        self.assertIn("exit status 255", result.reason)
        self.assertIn("Connection refused", result.reason)
        self.assertLess(len(result.reason), 300)

    def test_refused_host_key_is_reported_as_a_host_key_problem_not_a_connection_problem(self):
        changed = self.run_with(rc=255, err="@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @@@\nHost key verification failed.")
        self.assertEqual(changed.status, "host-key")
        self.assertIn("changed", changed.reason)
        self.assertIn("modal-sandbox host pin", changed.reason)
        unknown = self.run_with(rc=255, err="No ED25519 host key is known for h.example and you have requested strict checking.\nHost key verification failed.")
        self.assertEqual(unknown.status, "host-key")
        self.assertIn("modal-sandbox host pin", unknown.reason)

    def test_other_remote_failure_reports_exit_status(self):
        result = self.run_with(rc=2, err="cat: /x/.env: Permission denied")
        self.assertEqual(result.status, REMOTE_ERROR)
        self.assertIn("exit status 2", result.reason)
        self.assertIn("Permission denied", result.reason)

    def test_timeout_and_missing_ssh_binary_are_unreachable(self):
        self.assertEqual(self.run_with(raises=subprocess.TimeoutExpired("ssh", 3)).status, UNREACHABLE)
        self.assertEqual(self.run_with(raises=FileNotFoundError("ssh")).status, UNREACHABLE)

    def test_token_never_appears_in_repr_or_reasons(self):
        found = self.run_with(rc=0, out=f"ADMIN_TOKEN={SECRET}\n")
        self.assertTrue(found.found)
        self.assertNotIn(SECRET, repr(found))
        for result in (self.run_with(rc=255, err="x"), self.run_with(rc=0, out="A=1\n"), self.run_with(rc=0, out="ADMIN_TOKEN=\n")):
            self.assertNotIn(SECRET, result.reason)

    def test_extract_token_unquoted_inline_comment(self):
        self.assertEqual(extract_token("ADMIN_TOKEN=abc # note\n"), "abc")
        self.assertIsNone(extract_token(""))


class DeployReportsTokenSkipTests(unittest.TestCase):
    """deploy_resource_plane never skips the .env token sync silently."""

    def _deploy(self, result, env_text=None):
        from sandbox.infra_deploy import deploy_resource_plane
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        if env_text is not None:
            (root / ".env").write_text(env_text)
        cfg = VpsSshConfig(host="vps.example.com", key_path=Path("/k"))
        err = io.StringIO()
        with (
            patch("sandbox.infra_deploy.resolve_factory_root", return_value=root),
            patch("sandbox.infra_deploy.resolve_web_ui_credentials", return_value={"WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}),
            patch("sandbox.infra_deploy.prepare_resource_plane_deploy_env", return_value={}),
            patch("sandbox.infra_deploy.check_ssh_connection", return_value=True),
            patch("sandbox.infra_deploy.check_remote_docker", return_value=(True, "ok")),
            patch("sandbox.infra_deploy.cleanup_legacy_deployment_stack", return_value=False),
            patch("sandbox.infra_deploy.sync_resource_plane_to_vps", return_value=True),
            patch("sandbox.infra_deploy.execute_remote_deploy", return_value=(0, "")),
            patch("sandbox.infra_deploy.read_remote_admin_token", return_value=result),
            redirect_stderr(err),
        ):
            code = deploy_resource_plane(cfg, stream=False, sync_env=True)
        self.assertEqual(code, 0)
        return err.getvalue(), (root / ".env").read_text()

    def test_skip_says_why_and_how_to_set_it(self):
        err, env = self._deploy(rt.RemoteTokenResult(UNREACHABLE, "cannot connect to root@vps (ssh exit status 255): Host key verification failed."))
        self.assertIn("RESOURCE_PLANE_ADMIN_TOKEN was not synced", err)
        self.assertIn("Host key verification failed", err)
        self.assertNotIn("RESOURCE_PLANE_ADMIN_TOKEN=", env)

    def test_a_differing_kept_value_warns_without_printing_either_value(self):
        err, env = self._deploy(rt.RemoteTokenResult(FOUND, token="live-value-1"), 'RESOURCE_PLANE_ADMIN_TOKEN="stale-value-2"\n')
        self.assertIn("differs from ADMIN_TOKEN on the Factory Host", err)
        self.assertNotIn("live-value-1", err)
        self.assertNotIn("stale-value-2", err)
        self.assertIn("stale-value-2", env)  # an existing value is never overwritten

    def test_matching_value_stays_quiet(self):
        err, _ = self._deploy(rt.RemoteTokenResult(FOUND, token="same"), 'RESOURCE_PLANE_ADMIN_TOKEN="same"\n')
        self.assertEqual(err, "")


if __name__ == "__main__":
    unittest.main()
