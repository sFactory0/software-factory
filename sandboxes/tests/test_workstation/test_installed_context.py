"""View context reads what a running sandbox holds: stored context, each agent's instruction copy, and check-sf."""

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest

from sandbox.web import app
from sandbox.workstation import _inject
from sandbox.workstation import _installed_context as installed
from sandbox.workstation._context import WorkstationContext
from sandbox.workstation._inject import context_files, context_markdown

pytestmark = pytest.mark.slow_sandbox


CHECK_SF = Path(__file__).resolve().parents[2] / "shared" / "sandbox_context.py"

# What this launch's files say, and an earlier launch's block that an update has not reached.
CURRENT = WorkstationContext(
    kind="modal-vm-sandbox",
    backend="modal",
    isolation="vm",
    sandbox_id="sb-1",
    repository="acme/app",
    manifest_version=1,
    manifest_digest="sha256:0123",
    capabilities=("docker", "t3"),
    access={"factory_host": "available", "github": "available"},
)
STALE = WorkstationContext(kind="modal-sandbox", backend="modal", isolation="gvisor", sandbox_id="sb-1")


class _Stream:
    def __init__(self, text: str):
        self._text = text

    def read(self) -> str:
        return self._text


class _Proc:
    def __init__(self, code: int, out: str = "", err: str = ""):
        self._code = code
        self.stdout = _Stream(out)
        self.stderr = _Stream(err)

    def wait(self) -> int:
        return self._code


class SandboxTree:
    """The sandbox paths the route reads, pointed at real files under a temporary directory."""

    def __init__(self, root: Path, monkeypatch):
        self.checkout = root / "checkout"
        self.checkout.mkdir()
        self.files = {
            "stored_json": root / "etc/factory/workstation.json",
            "stored_markdown": root / "etc/factory/workstation.md",
            "claude": root / "etc/claude-code/CLAUDE.md",
            "codex": root / "etc/codex/config.toml",
            "launch_record": root / "etc/software-factory-version.json",
            "workspace_marker": root / "workspace-target-dir",
        }
        monkeypatch.setattr(installed, "CONTEXT_JSON_PATH", str(self.files["stored_json"]))
        monkeypatch.setattr(installed, "CONTEXT_MARKDOWN_PATH", str(self.files["stored_markdown"]))
        monkeypatch.setattr(
            installed,
            "INSTRUCTION_FILES",
            (("claude", str(self.files["claude"])), ("codex", str(self.files["codex"]))),
        )
        monkeypatch.setattr(installed, "LAUNCH_RECORD_PATH", str(self.files["launch_record"]))
        monkeypatch.setattr(installed, "WORKSPACE_MARKER_PATH", str(self.files["workspace_marker"]))
        self.write("launch_record", json.dumps({"target_dir": str(self.checkout)}))
        self.write("workspace_marker", str(self.checkout))

    def write(self, key: str, content: str | bytes) -> None:
        path = self.files[key]
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")

    def install_stored(self, workstation: WorkstationContext) -> None:
        """Write the two context files exactly as the launcher writes them."""
        stored = context_files(workstation)
        self.write("stored_json", stored[_inject.CONTEXT_JSON_PATH])
        self.write("stored_markdown", stored[_inject.CONTEXT_MARKDOWN_PATH])

    def install_claude(self, workstation: WorkstationContext) -> None:
        self.write("claude", "# Factory delegation policy\n\n" + context_markdown(workstation))

    def install_codex(self, workstation: WorkstationContext) -> None:
        self.write("codex", "developer_instructions = '''\n" + context_markdown(workstation) + "'''\n")


class LocalSandbox:
    """A running sandbox whose execs run as local processes: the real probe reads real files, and check-sf runs."""

    def __init__(self, tree: SandboxTree, *, orientation: _Proc | None = None):
        self.tree = tree
        self.orientation = orientation
        self.execs: list[dict] = []

    def poll(self):
        return None

    def exec(self, *args, timeout=None, workdir=None):
        self.execs.append({"args": args, "workdir": workdir})
        if args[0] == "python3":
            done = subprocess.run([sys.executable, *args[1:]], capture_output=True, text=True, timeout=120, check=False)
        else:
            if self.orientation is not None:
                return self.orientation
            env = {**os.environ, "WORKSTATION_CONTEXT_FILE": str(self.tree.files["stored_json"])}
            command = [sys.executable, str(CHECK_SF), *args[1:], "--version-file", str(self.tree.files["launch_record"])]
            done = subprocess.run(command, cwd=workdir, env=env, capture_output=True, text=True, timeout=120, check=False)
        return _Proc(done.returncode, done.stdout, done.stderr)


@pytest.fixture
def tree(tmp_path, monkeypatch) -> SandboxTree:
    return SandboxTree(tmp_path, monkeypatch)


@pytest.fixture
def client(monkeypatch) -> TestClient:
    monkeypatch.setenv("WEB_UI_USERNAME", "testadmin")
    monkeypatch.setenv("WEB_UI_PASSWORD", "testpassword")
    auth = base64.b64encode(b"testadmin:testpassword").decode("utf-8")
    return TestClient(app, headers={"Authorization": f"Basic {auth}"})


def _serve(monkeypatch, sb, calls: list | None = None) -> None:
    def lookup(sandbox_id, profile=None):
        if calls is not None:
            calls.append((sandbox_id, profile))
        return sb, profile, None

    monkeypatch.setattr(installed, "lookup_sandbox", lookup)


def test_reports_each_agent_copy_against_the_stored_context_and_the_checkout_report(tree, client, monkeypatch):
    tree.install_stored(CURRENT)
    tree.install_claude(CURRENT)
    tree.install_codex(STALE)
    sb = LocalSandbox(tree)
    _serve(monkeypatch, sb)

    res = client.get("/api/sandboxes/sb-1/context")

    assert res.status_code == 200
    body = res.json()
    assert body["available"] is True
    assert body["observed_at"]
    assert body["inspected_from"] == str(tree.checkout)
    assert body["workstation"]["document"] == CURRENT.document()
    assert body["workstation"]["markdown"] == CURRENT.markdown()
    assert body["workstation"]["error"] is None
    copies = {item["agent"]: item for item in body["instructions"]}
    assert copies["claude"]["state"] == "matches"
    assert copies["claude"]["markdown"] == CURRENT.markdown()
    assert copies["codex"]["state"] == "differs"
    assert copies["codex"]["markdown"] == STALE.markdown()
    assert body["orientation"]["error"] is None
    assert body["orientation"]["report"]["schema"] == 1
    assert body["orientation"]["report"]["workstation"]["kind"] == "modal-vm-sandbox"
    assert [call["args"][:2] for call in sb.execs] == [("python3", "-c"), ("check-sf", "--context")]
    assert sb.execs[1]["workdir"] == str(tree.checkout)


def test_a_plain_heading_block_without_markers_is_read_as_the_instruction_copy(tree, client, monkeypatch):
    tree.install_stored(CURRENT)
    tree.write("claude", "# Existing notes\n\n" + CURRENT.markdown())
    tree.write("codex", "prefix\n\n" + CURRENT.markdown())
    _serve(monkeypatch, LocalSandbox(tree))

    copies = {item["agent"]: item for item in client.get("/api/sandboxes/sb-1/context").json()["instructions"]}

    assert copies["claude"]["state"] == "matches"
    assert copies["codex"]["state"] == "matches"
    assert copies["claude"]["markdown"].strip() == CURRENT.markdown().strip()


def test_names_an_absent_instruction_file_and_a_file_without_the_block(tree, client, monkeypatch):
    tree.install_stored(CURRENT)
    tree.write("codex", "model = 'some-model'\n")
    _serve(monkeypatch, LocalSandbox(tree))

    copies = client.get("/api/sandboxes/sb-1/context").json()["instructions"]

    assert {item["agent"]: item["state"] for item in copies} == {"claude": "file_missing", "codex": "no_block"}
    assert all(item["markdown"] is None for item in copies)


def test_a_stored_context_that_is_not_installed_leaves_each_copy_unknown_but_shows_its_block(tree, client, monkeypatch):
    tree.install_claude(CURRENT)
    tree.install_codex(CURRENT)
    _serve(monkeypatch, LocalSandbox(tree))

    body = client.get("/api/sandboxes/sb-1/context").json()

    assert body["workstation"]["document"] is None
    assert body["workstation"]["markdown"] is None
    assert "is not installed" in body["workstation"]["error"]
    assert {item["state"] for item in body["instructions"]} == {"unknown"}
    assert all(item["markdown"] == CURRENT.markdown() for item in body["instructions"])


def test_invalid_stored_json_is_named_while_the_markdown_still_compares(tree, client, monkeypatch):
    tree.write("stored_json", "{not json")
    tree.write("stored_markdown", CURRENT.markdown())
    tree.install_claude(CURRENT)
    _serve(monkeypatch, LocalSandbox(tree))

    body = client.get("/api/sandboxes/sb-1/context").json()

    assert body["workstation"]["document"] is None
    assert "is not valid JSON" in body["workstation"]["error"]
    assert body["workstation"]["markdown"] == CURRENT.markdown()
    assert [item["state"] for item in body["instructions"] if item["agent"] == "claude"] == ["matches"]


def test_an_instruction_file_that_is_not_utf8_is_unknown_with_its_error(tree, client, monkeypatch):
    tree.install_stored(CURRENT)
    tree.write("codex", b"\xff\xfe\x00 not text")
    _serve(monkeypatch, LocalSandbox(tree))

    codex = next(item for item in client.get("/api/sandboxes/sb-1/context").json()["instructions"] if item["agent"] == "codex")

    assert codex["state"] == "unknown"
    assert "is unreadable" in codex["error"]
    assert codex["markdown"] is None


def test_the_report_runs_from_the_workspace_marker_then_from_the_sandbox_default_when_the_launch_record_has_no_target(
    tree, client, monkeypatch
):
    tree.install_stored(CURRENT)
    tree.write("launch_record", json.dumps({"schema": 1}))
    sb = LocalSandbox(tree)
    _serve(monkeypatch, sb)

    marked = client.get("/api/sandboxes/sb-1/context").json()
    assert marked["inspected_from"] == str(tree.checkout)
    assert sb.execs[-1]["workdir"] == str(tree.checkout)

    tree.files["workspace_marker"].unlink()
    unmarked = client.get("/api/sandboxes/sb-1/context").json()
    assert unmarked["inspected_from"] is None
    assert sb.execs[-1]["workdir"] is None


def test_a_stopped_sandbox_is_unavailable_and_is_not_inspected(client, monkeypatch):
    sb = MagicMock()
    sb.poll.return_value = 0
    _serve(monkeypatch, sb)

    body = client.get("/api/sandboxes/sb-1/context").json()

    assert body["available"] is False
    assert body["reason"] == "Sandbox is not running."
    assert body["workstation"] is None
    sb.exec.assert_not_called()


def test_a_failed_probe_is_a_gateway_error_not_an_empty_context(client, monkeypatch):
    sb = MagicMock()
    sb.poll.return_value = None
    sb.exec.return_value = _Proc(1, "", "sandbox terminated")
    _serve(monkeypatch, sb)

    res = client.get("/api/sandboxes/sb-1/context")

    assert res.status_code == 502
    assert "sandbox terminated" in res.json()["detail"]


def test_a_probe_that_prints_nothing_is_a_gateway_error_naming_the_missing_context(client, monkeypatch):
    sb = MagicMock()
    sb.poll.return_value = None
    sb.exec.return_value = _Proc(0, "", "")
    _serve(monkeypatch, sb)

    res = client.get("/api/sandboxes/sb-1/context")

    assert res.status_code == 502
    assert "no readable context" in res.json()["detail"]


def test_a_failed_orientation_report_keeps_the_stored_context_and_the_copies(tree, client, monkeypatch):
    tree.install_stored(CURRENT)
    tree.install_claude(CURRENT)
    _serve(monkeypatch, LocalSandbox(tree, orientation=_Proc(1, "", "no launch record")))

    body = client.get("/api/sandboxes/sb-1/context").json()

    assert body["available"] is True
    assert body["workstation"]["document"] == CURRENT.document()
    assert {item["agent"]: item["state"] for item in body["instructions"]}["claude"] == "matches"
    assert body["orientation"]["report"] is None
    assert "exited with status 1" in body["orientation"]["error"]
    assert "no launch record" in body["orientation"]["error"]


def test_an_orientation_output_that_is_not_json_is_reported_as_unreadable(tree, client, monkeypatch):
    tree.install_stored(CURRENT)
    _serve(monkeypatch, LocalSandbox(tree, orientation=_Proc(0, "Software Factory context\n")))

    orientation = client.get("/api/sandboxes/sb-1/context").json()["orientation"]

    assert orientation["report"] is None
    assert orientation["error"] == "check-sf did not print a JSON report."


def test_an_unknown_sandbox_is_not_found_and_the_profile_reaches_the_lookup(client, monkeypatch):
    calls: list = []

    def missing(sandbox_id, profile=None):
        calls.append((sandbox_id, profile))
        return None, None, "Sandbox 'sb-9' was not found in profile team-a."

    monkeypatch.setattr(installed, "lookup_sandbox", missing)

    res = client.get("/api/sandboxes/sb-9/context?profile=team-a")

    assert res.status_code == 404
    assert res.json()["detail"] == "Sandbox 'sb-9' was not found in profile team-a."
    assert calls == [("sb-9", "team-a")]


def test_the_context_route_requires_the_dashboard_login(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "testadmin")
    monkeypatch.setenv("WEB_UI_PASSWORD", "testpassword")

    res = TestClient(app).get("/api/sandboxes/sb-1/context")

    assert res.status_code == 401
