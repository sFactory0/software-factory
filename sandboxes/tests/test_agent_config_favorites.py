"""Sync a running sandbox's T3 Code favorites into the Orchestration Spec t3.favorites."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest

from sandbox.agent_config import _favorites
from sandbox.agent_config._compiler import compile_t3_defaults
from sandbox.agent_config._core import load_default
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.docker import _access
from sandbox.docker._client import DockerExecResult
from sandbox.web import app

pytestmark = pytest.mark.slow_sandbox

FAV_A = {"provider": "opencode", "model": "opencode-go/deepseek-v4.1-flash"}
FAV_B = {"provider": "codex", "model": "gpt-6.1-sol"}
FAV_C = {"provider": "claudeAgent", "model": "claude-haiku-5-5"}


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


class LocalSandbox:
    """A running sandbox whose execs run as local processes, so the real read probe reads real files."""

    def __init__(self, *, running: bool = True, exec_error: Exception | None = None):
        self.running = running
        self.exec_error = exec_error
        self.execs: list[dict] = []

    def poll(self):
        return None if self.running else 1

    def exec(self, *args, timeout=None, workdir=None):
        self.execs.append({"args": args, "timeout": timeout, "workdir": workdir})
        if self.exec_error is not None:
            raise self.exec_error
        done = subprocess.run([sys.executable, *args[1:]], capture_output=True, text=True, timeout=120, check=False)
        return _Proc(done.returncode, done.stdout, done.stderr)


class FakeDockerClient:
    """The Docker management client seam: records commands and runs exec as local processes."""

    def __init__(self):
        self.commands: list[list[str]] = []
        self.writes: list[tuple[str, str]] = []

    def get_sandbox(self, uid: str) -> dict:
        return {"core": {"status": "running"}}

    def exec(self, uid: str, cmd, **kwargs) -> DockerExecResult:
        self.commands.append(list(cmd))
        done = subprocess.run([sys.executable, *cmd[1:]], capture_output=True, text=True, timeout=120, check=False)
        return DockerExecResult(done.returncode, done.stdout, done.stderr)

    def write_file(self, uid: str, path: str, content: bytes, **kwargs) -> None:
        self.writes.append((path, content.decode("utf-8", "replace")))


@pytest.fixture
def client(tmp_path, monkeypatch):
    store = FactoryStateStore(root_dir=tmp_path)
    set_default_store(store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    token = base64.b64encode(b"operator:password").decode()
    with TestClient(app, headers={"Authorization": f"Basic {token}"}) as c:
        c.store = store
        yield c
    set_default_store(None)


def _settings(path: Path, document: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(document, str):
        path.write_text(document, encoding="utf-8")
    else:
        path.write_text(json.dumps(document), encoding="utf-8")
    return path


@pytest.fixture
def modal_settings(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "modal-settings.json"
    monkeypatch.setattr(_favorites, "MODAL_SETTINGS_PATH", str(path))
    return path


@pytest.fixture
def docker_settings(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "docker-settings.json"
    monkeypatch.setattr(_favorites, "DOCKER_SETTINGS_PATH", str(path))
    return path


def _serve_modal(monkeypatch, sandbox) -> None:
    monkeypatch.setattr("sandbox.lifecycle.lookup_sandbox", lambda sandbox_id, profile=None: (sandbox, profile, None))


def _saved_favorites(store: FactoryStateStore) -> list[dict]:
    return store.get_agent_config()[0]["t3"]["favorites"]


def test_settings_paths_match_modal_and_docker_cloud_t3_locations():
    assert _favorites.MODAL_SETTINGS_PATH == "/root/.t3/userdata/settings.json"
    assert _favorites.DOCKER_SETTINGS_PATH == "/sandbox/.t3/userdata/settings.json"


def test_modal_read_returns_favorites_in_sandbox_order_and_omits_extra_keys(
    client, modal_settings, monkeypatch,
):
    _settings(modal_settings, {
        "defaultThreadEnvMode": "local",
        "favorites": [
            {**FAV_A, "label": "not carried", "unexpected": True},
            FAV_B,
        ],
    })
    sandbox = LocalSandbox()
    _serve_modal(monkeypatch, sandbox)

    res = client.get("/api/sandboxes/sb-1/t3-favorites?profile=alpha")

    assert res.status_code == 200
    body = res.json()
    assert body["available"] is True
    assert body["reason"] is None
    assert body["favorites"] == [FAV_A, FAV_B]
    assert body["saved"] == load_default()["t3"]["favorites"]
    assert body["diff"]["added"] == []
    assert body["diff"]["removed"] == load_default()["t3"]["favorites"][2:]
    assert body["diff"]["identical"] is False
    assert body["diff"]["reordered"] is False
    assert body["t3_state"] == "following"
    assert sandbox.execs[0]["args"][-1] == str(modal_settings)
    assert len(sandbox.execs) == 1


def test_docker_cloud_read_dispatches_to_docker_sandbox_and_reads_its_settings_path(
    client, docker_settings, monkeypatch,
):
    client.store.save_agent_config({"t3": {**load_default()["t3"], "favorites": [FAV_A]}})
    _settings(docker_settings, {"favorites": [FAV_B, FAV_C]})
    docker = FakeDockerClient()
    monkeypatch.setattr(_access, "docker_client", lambda: docker)

    res = client.get("/api/sandboxes/docker-abc123/t3-favorites")

    assert res.status_code == 200
    body = res.json()
    assert body["available"] is True
    assert body["favorites"] == [FAV_B, FAV_C]
    assert body["saved"] == [FAV_A]
    assert body["diff"]["removed"] == [FAV_A]
    assert body["diff"]["added"] == [FAV_B, FAV_C]
    assert docker.commands[0][-1] == str(docker_settings)
    assert docker.writes == []
    assert len(docker.commands) == 1


def test_order_only_difference_is_flagged_as_reordered_without_added_or_removed(
    client, modal_settings, monkeypatch,
):
    client.store.save_agent_config({"t3": {**load_default()["t3"], "favorites": [FAV_A, FAV_B]}})
    _settings(modal_settings, {"favorites": [FAV_B, FAV_A]})
    _serve_modal(monkeypatch, LocalSandbox())

    body = client.get("/api/sandboxes/sb-1/t3-favorites").json()

    assert body["available"] is True
    assert body["saved"] == [FAV_A, FAV_B]
    assert body["favorites"] == [FAV_B, FAV_A]
    assert body["diff"] == {
        "removed": [], "added": [], "reordered": True, "identical": False,
    }
    assert body["t3_state"] == "customized"


def test_identical_favorites_report_no_difference(client, modal_settings, monkeypatch):
    client.store.save_agent_config({"t3": {**load_default()["t3"], "favorites": [FAV_A]}})
    _settings(modal_settings, {"favorites": [FAV_A]})
    _serve_modal(monkeypatch, LocalSandbox())

    body = client.get("/api/sandboxes/sb-1/t3-favorites").json()

    assert body["available"] is True
    assert body["diff"] == {
        "removed": [], "added": [], "reordered": False, "identical": True,
    }


def test_diff_favorites_handles_removed_added_and_duplicates_without_reordering():
    diff = _favorites.diff_favorites([FAV_A, FAV_B, FAV_B], [FAV_B, FAV_C])

    assert [entry.model_dump() for entry in diff.removed] == [FAV_A, FAV_B]
    assert [entry.model_dump() for entry in diff.added] == [FAV_C]
    assert diff.reordered is False
    assert diff.identical is False


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("{not json", "is not valid JSON"),
        ("[]", "is not a JSON object"),
        ('{"favorites": {}}', "favorites must be a list"),
        ('{"favorites": ["model"]}', "entry 1 must be an object"),
        ('{"favorites": [{"provider": "codex"}]}', "entry 1 needs string provider and model"),
        ('{"favorites": [{"provider": "codex", "model": 7}]}', "entry 1 needs string provider and model"),
        ('{"favorites": [{"provider": " ", "model": "x"}]}', "entry 1 needs string provider and model"),
    ],
)
def test_parse_favorites_rejects_malformed_settings(text, message):
    with pytest.raises(ValueError, match=message):
        _favorites.parse_favorites(text, "/root/.t3/userdata/settings.json")


def test_parse_favorites_treats_absent_favorites_as_empty_and_drops_extra_keys():
    assert _favorites.parse_favorites("{}") == []
    assert _favorites.parse_favorites(json.dumps({"favorites": [{**FAV_A, "extra": 1}]})) == [FAV_A]


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (None, "is not present in the sandbox yet"),
        ("{not json", "is not valid JSON"),
        ({"favorites": [{"provider": "codex"}]}, "favorites are malformed"),
    ],
)
def test_unreadable_or_malformed_settings_are_reported_unavailable(
    client, modal_settings, monkeypatch, content, reason,
):
    if content is not None:
        _settings(modal_settings, content)
    sandbox = LocalSandbox()
    _serve_modal(monkeypatch, sandbox)

    res = client.get("/api/sandboxes/sb-1/t3-favorites")

    assert res.status_code == 200
    body = res.json()
    assert body["available"] is False
    assert reason in body["reason"]
    assert body["favorites"] is None
    assert body["diff"]["identical"] is True
    assert len(sandbox.execs) == 1


def test_unreadable_settings_file_is_reported_unavailable(client, modal_settings, monkeypatch):
    modal_settings.mkdir(parents=True)
    _serve_modal(monkeypatch, LocalSandbox())

    body = client.get("/api/sandboxes/sb-1/t3-favorites").json()

    assert body["available"] is False
    assert "is unreadable" in body["reason"]


def test_stopped_and_unreachable_sandboxes_report_a_clear_reason(client, monkeypatch, modal_settings):
    stopped = LocalSandbox(running=False)
    _serve_modal(monkeypatch, stopped)
    body = client.get("/api/sandboxes/sb-1/t3-favorites").json()
    assert (body["available"], body["reason"]) == (False, "Sandbox is not running.")
    assert stopped.execs == []

    unreachable = LocalSandbox(exec_error=RuntimeError("boom"))
    _serve_modal(monkeypatch, unreachable)
    body = client.get("/api/sandboxes/sb-1/t3-favorites").json()
    assert body["available"] is False
    assert "Could not reach the sandbox" in body["reason"]


def test_openshell_sandbox_reports_unavailable_without_exec(client, monkeypatch):
    monkeypatch.setattr(client.store, "get_sandbox_features", lambda sandbox_id: MagicMock(backend="openshell"))

    body = client.get("/api/sandboxes/openshell-device/t3-favorites").json()

    assert body["available"] is False
    assert "Modal and Docker Cloud" in body["reason"]


def test_sync_replaces_saved_favorites_in_sandbox_order_and_preserves_other_t3_settings(
    client, modal_settings, monkeypatch,
):
    custom = {**load_default()["t3"], "default_thread_env_mode": "local", "favorites": [FAV_C]}
    client.store.save_agent_config({"t3": custom})
    _settings(modal_settings, {
        "defaultThreadEnvMode": "worktree",
        "sidebarAutoSettleAfterDays": 99,
        "favorites": [FAV_B, FAV_A],
    })
    sandbox = LocalSandbox()
    _serve_modal(monkeypatch, sandbox)

    res = client.post("/api/sandboxes/sb-1/t3-favorites/sync?profile=alpha")

    assert res.status_code == 200
    body = res.json()
    assert body["available"] is True
    assert body["favorites"] == [FAV_B, FAV_A]
    assert body["saved"] == [FAV_B, FAV_A]
    assert body["diff"]["identical"] is True
    assert body["t3_state"] == "customized"
    effective, statuses = client.store.get_agent_config()
    assert effective["t3"] == {**custom, "favorites": [FAV_B, FAV_A]}
    assert statuses["t3"]["state"] == "customized"
    assert compile_t3_defaults(effective)["favorites"] == [FAV_B, FAV_A]
    config = client.get("/api/agent-config").json()
    assert config["document"]["t3"]["favorites"] == [FAV_B, FAV_A]
    assert config["sections"]["t3"]["state"] == "customized"
    assert len(sandbox.execs) == 1


def test_sync_equal_to_the_builtin_default_returns_the_t3_section_to_following(
    client, modal_settings, monkeypatch,
):
    custom = {**load_default()["t3"], "favorites": [FAV_C]}
    client.store.save_agent_config({"t3": custom})
    _settings(modal_settings, {"favorites": load_default()["t3"]["favorites"]})
    _serve_modal(monkeypatch, LocalSandbox())

    body = client.post("/api/sandboxes/sb-1/t3-favorites/sync").json()

    assert body["t3_state"] == "following"
    effective, statuses = client.store.get_agent_config()
    assert effective["t3"] == load_default()["t3"]
    assert statuses["t3"]["state"] == "following"


def test_sync_failure_leaves_the_spec_unchanged_and_reports_why(
    client, modal_settings, monkeypatch,
):
    custom = {**load_default()["t3"], "favorites": [FAV_C]}
    client.store.save_agent_config({"t3": custom})

    _settings(modal_settings, {"favorites": [{"provider": "codex"}]})
    _serve_modal(monkeypatch, LocalSandbox())
    malformed = client.post("/api/sandboxes/sb-1/t3-favorites/sync")
    assert malformed.status_code == 409
    assert "malformed" in malformed.json()["detail"]
    assert _saved_favorites(client.store) == [FAV_C]

    _serve_modal(monkeypatch, LocalSandbox(exec_error=RuntimeError("boom")))
    unreachable = client.post("/api/sandboxes/sb-1/t3-favorites/sync")
    assert unreachable.status_code == 409
    assert "Could not reach the sandbox" in unreachable.json()["detail"]
    assert _saved_favorites(client.store) == [FAV_C]

    modal_settings.unlink()
    _serve_modal(monkeypatch, LocalSandbox())
    missing = client.post("/api/sandboxes/sb-1/t3-favorites/sync")
    assert missing.status_code == 409
    assert "is not present in the sandbox" in missing.json()["detail"]
    assert _saved_favorites(client.store) == [FAV_C]


def test_unknown_sandbox_is_not_found(client, monkeypatch, modal_settings):
    monkeypatch.setattr(
        "sandbox.lifecycle.lookup_sandbox",
        lambda sandbox_id, profile=None: (None, profile, "Sandbox 'sb-9' was not found in profile team-a."),
    )

    res = client.get("/api/sandboxes/sb-9/t3-favorites?profile=team-a")

    assert res.status_code == 404
    assert res.json()["detail"] == "Sandbox 'sb-9' was not found in profile team-a."


def test_t3_favorites_routes_require_the_dashboard_login(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "testadmin")
    monkeypatch.setenv("WEB_UI_PASSWORD", "testpassword")
    unauthenticated = TestClient(app)

    assert unauthenticated.get("/api/sandboxes/sb-1/t3-favorites").status_code == 401
    assert unauthenticated.post("/api/sandboxes/sb-1/t3-favorites/sync").status_code == 401
