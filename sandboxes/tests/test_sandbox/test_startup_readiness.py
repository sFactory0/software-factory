"""Fresh launches must not report success while repository setup is still running."""

import json
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from sandbox.launcher import SandboxLauncher
from sandbox._sandbox_startup import wait_for_startup
from sandbox.web import app


def test_stream_reports_startup_crash_instead_of_success(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "fixture")
    sandbox = MagicMock()
    sandbox.object_id = "sb-fresh-startup-crash"
    # Creation succeeds; dependency installation crashes before services are ready.
    sandbox.poll.side_effect = [None, 134]
    sandbox.wait_until_ready.side_effect = RuntimeError("Sandbox terminated before readiness")
    sandbox.stderr.read.return_value = "FATAL ERROR: JavaScript heap out of memory (pnpm install)"
    launcher = SandboxLauncher(
        repo_root=tmp_path,
        build_image_fn=MagicMock(),
        load_pubkey_fn=lambda: "ssh-ed25519 fixture",
        resolve_git_identity_fn=dict,
        resolve_provenance_fn=lambda _: {},
    )
    with (
        patch("sandbox.launcher.wait_for_startup", wraps=wait_for_startup),
        patch("modal.App.lookup"),
        patch("modal.Sandbox.create", return_value=sandbox),
        patch("sandbox.launcher.SandboxLauncher.run", side_effect=lambda req, **_: launcher.launch(req)),
    ):
        response = TestClient(app).post(
            "/api/sandboxes/stream", auth=("operator", "fixture"),
            json={"mode": "standalone", "name": "fresh-startup-crash", "vm": False,
                  "memory": None, "t3": False, "modal": False, "sops": False},
        )
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert not any(event["type"] == "done" for event in events), events
    assert events[-1]["type"] == "error"
    assert "134" in events[-1]["detail"]
    assert "heap out of memory" in events[-1]["detail"]


def test_startup_waits_before_publishing_success():
    sandbox = MagicMock()
    sandbox.poll.return_value = None
    events = []
    sandbox.wait_until_ready.side_effect = lambda **_: events.append("ready")
    wait_for_startup(sandbox, events.append)
    assert events.index("ready") < events.index("✓ Sandbox startup completed.")
    sandbox.terminate.assert_not_called()


def test_startup_timeout_terminates_only_new_sandbox():
    import pytest

    sandbox = MagicMock()
    sandbox.poll.return_value = None
    sandbox.wait_until_ready.side_effect = TimeoutError("probe timed out")
    with pytest.raises(RuntimeError, match="startup did not complete"):
        wait_for_startup(sandbox, lambda _: None, timeout=1)
    sandbox.terminate.assert_called_once_with(wait=True)


def test_clean_exit_is_not_a_running_sandbox():
    import pytest

    sandbox = MagicMock()
    sandbox.poll.return_value = 0
    sandbox.stderr.read.return_value = ""
    with pytest.raises(RuntimeError, match="exit code 0"):
        wait_for_startup(sandbox, lambda _: None)
    sandbox.wait_until_ready.assert_not_called()


def test_readiness_checks_startup_child_not_modal_runtime_agent(tmp_path):
    import subprocess
    import sys
    from sandbox._sandbox_startup import STARTUP_READY_CHECK

    proc = tmp_path / "proc"
    for pid, command in [(1, b'/__modal/runch-agent\0runch.memory_bursting\0'),
                         (42, b'bash\0/root/.startup/startup.sh\0main\0')]:
        (proc / str(pid)).mkdir(parents=True)
        (proc / str(pid) / "cmdline").write_bytes(command)
    check = STARTUP_READY_CHECK.replace("Path('/proc')", f"Path({str(proc)!r})")
    assert subprocess.run([sys.executable, "-c", check]).returncode == 1
    (proc / "42" / "cmdline").write_bytes(b'sleep\0infinity\0')
    assert subprocess.run([sys.executable, "-c", check]).returncode == 0


def test_quiet_startup_keeps_launch_stream_alive(monkeypatch):
    import queue
    from types import SimpleNamespace
    from sandbox.core import LaunchResponse

    class QuietQueue(queue.Queue):
        quiet = True

        def get(self, *args, **kwargs):
            if self.quiet:
                self.quiet = False
                raise queue.Empty
            return super().get(*args, **kwargs)

    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "fixture")
    with (
        patch("sandbox.web.queue", SimpleNamespace(Queue=QuietQueue, Empty=queue.Empty)),
        patch("sandbox.launcher.launch_sandbox", return_value=(MagicMock(), LaunchResponse(
            sandbox_id="sb-ready", app_name="ready", sandbox_name="ready-1234",
        ))),
    ):
        response = TestClient(app).post(
            "/api/sandboxes/stream", auth=("operator", "fixture"),
            json={"mode": "standalone", "name": "ready"},
        )
    assert ": keepalive\n\n" in response.text
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "done"
