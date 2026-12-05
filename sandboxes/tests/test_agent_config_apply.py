from pathlib import Path
import base64
import json
import subprocess
import sys
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest

from sandbox.agent_config import _apply
from sandbox.agent_config._compiler import compile_files
from sandbox.agent_config._core import load_default
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.web import app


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


def _sandbox_with_result(result, code=0):
    process = MagicMock()
    process.stdout.read.return_value = result
    process.wait.return_value = code
    sandbox = MagicMock()
    sandbox.exec.return_value = process
    return sandbox


def test_effects_cover_compiler_paths_once_and_include_new_sandbox():
    paths = [effect.path for effect in _apply.EFFECTS]
    assert len(paths) == len(set(paths))
    assert set(paths) == set(compile_files(load_default()))
    assert {effect.effect for effect in _apply.EFFECTS} == {"new_session", "new_sandbox"}
    assert next(effect for effect in _apply.EFFECTS if effect.path.endswith("t3-defaults.json")).effect == "new_sandbox"
    assert next(effect for effect in _apply.EFFECTS if effect.path.endswith("managed-settings.json")).effect == "new_session"


def test_effect_table_agrees_with_compile_files_when_a_path_is_added():
    with patch.object(_apply._compiler, "compile_files", return_value={"/new/path": "x"}):
        try:
            _apply._validate_effects()
        except ValueError as exc:
            assert "cover every compiled path" in str(exc)
        else:
            raise AssertionError("a new compiler path must require an effect row")


def test_apply_one_reports_files_and_effects_and_runs_one_exec():
    spec = load_default()
    info = {"id": "sb-1", "name": "dev", "profile": "p"}
    sandbox = _sandbox_with_result('{"ok": true, "changed": true, "message": "selected", "applied": ["/etc/codex/config.toml", "writing_model"]}')
    with patch("sandbox.lifecycle.lookup_sandbox", return_value=(sandbox, "p", None)):
        result = _apply._apply_one(info, spec)
    assert result == {
        "sandbox": {"id": "sb-1", "name": "dev", "profile": "p"}, "ok": True,
        "applied": ["/etc/codex/config.toml", "writing_model"],
        "needs_new_session": ["/etc/codex/config.toml"], "needs_relaunch": [],
        "needs_new_sandbox": [], "message": "selected",
    }
    assert sandbox.exec.call_count == 1
    assert "os.execvp(sys.argv[2], sys.argv[2:])" in sandbox.exec.call_args.args[2]
    assert "not _same(Path(name), text)" in sandbox.exec.call_args.args[2]


def test_no_changes_does_not_install_files_but_still_runs_writing_model_patch():
    sandbox = _sandbox_with_result('{"ok": true, "changed": false, "message": "already selected", "applied": []}')
    with patch("sandbox.lifecycle.lookup_sandbox", return_value=(sandbox, "p", None)):
        result = _apply._apply_one({"id": "sb", "running": True}, load_default())
    driver = sandbox.exec.call_args.args[2]
    assert "if changed:" in driver
    assert "if result.get('changed')" in driver
    assert result["applied"] == []


def test_writing_model_failure_keeps_successfully_applied_files_listed():
    sandbox = _sandbox_with_result('{"ok": false, "changed": false, "message": "Writing Model unavailable", "applied": ["/etc/codex/config.toml"]}')
    with patch("sandbox.lifecycle.lookup_sandbox", return_value=(sandbox, "p", None)):
        result = _apply._apply_one({"id": "sb", "running": True}, load_default())
    assert result["ok"] is False
    assert result["applied"] == ["/etc/codex/config.toml"]
    assert result["needs_new_session"] == ["/etc/codex/config.toml"]


def test_apply_failures_are_isolated_and_timeout_is_reported():
    infos = [{"id": "ok", "running": True}, {"id": "timeout", "running": True}]
    sandbox = _sandbox_with_result('{"ok": true, "changed": false, "message": "ready", "applied": []}')

    def lookup(sandbox_id, profile):
        if sandbox_id == "timeout":
            raise TimeoutError()
        return sandbox, profile, None

    with patch("sandbox.lifecycle.get_sandboxes", return_value=infos), \
         patch("sandbox.lifecycle.lookup_sandbox", side_effect=lookup):
        rows = _apply.apply_to_running(load_default())
    assert rows[0]["ok"] is True
    assert len(rows) == 2
    assert rows[1]["ok"] is False and "TimeoutError" in rows[1]["message"]


def test_customized_default_changed_content_is_applied_without_mutation():
    spec = load_default()
    spec["subagents"]["roles"]["default"]["delegate"]["model"] = "custom-model"
    before = spec["subagents"]["roles"]["default"]["delegate"]["model"]
    sandbox = _sandbox_with_result('{"ok": true, "changed": false, "message": "already selected", "applied": []}')
    with patch("sandbox.lifecycle.lookup_sandbox", return_value=(sandbox, "p", None)):
        _apply._apply_one({"id": "sb", "running": True}, spec)
    assert spec["subagents"]["roles"]["default"]["delegate"]["model"] == before
    args = sandbox.exec.call_args.args
    assert 'custom-model' in args[3]


def _run_driver(files: dict[str, str], entry: dict, settings_path: Path) -> dict:
    proc = subprocess.run(
        [sys.executable, "-c", _apply._driver(), json.dumps(files), json.dumps(entry), str(settings_path)],
        capture_output=True, text=True, check=True,
    )
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_driver_installs_atomically_patches_and_skips_writes_when_unchanged(tmp_path):
    target_codex = tmp_path / "codex.toml"
    target_t3 = tmp_path / "t3-defaults.json"
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"providerInstances": {"agy": {"driver": "antigravity", "enabled": True}}}), encoding="utf-8")
    spec = load_default()
    entry = _apply._writing_model_entry(spec)
    files = {str(target_codex): "developer_instructions = 'hi'\n", str(target_t3): "{}"}

    first = _run_driver(files, entry, settings)
    assert first["ok"] is True
    assert first["applied"] == [str(target_codex), str(target_t3), "writing_model"]
    assert target_codex.stat().st_mode & 0o777 == 0o644
    inode_before = (target_codex.stat().st_ino, settings.stat().st_ino)

    second = _run_driver(files, entry, settings)
    assert second["ok"] is True
    assert second["applied"] == []
    assert (target_codex.stat().st_ino, settings.stat().st_ino) == inode_before


def test_driver_keeps_installed_files_when_writing_model_fails(tmp_path):
    target_codex = tmp_path / "codex.toml"
    missing_settings = tmp_path / "missing-settings.json"
    spec = load_default()
    entry = _apply._writing_model_entry(spec)
    files = {str(target_codex): "developer_instructions = 'hi'\n"}

    result = _run_driver(files, entry, missing_settings)
    assert result["ok"] is False
    assert "does not exist yet" in result["message"]
    assert result["applied"] == [str(target_codex)]
    assert target_codex.read_text(encoding="utf-8") == "developer_instructions = 'hi'\n"


def test_unknown_writing_model_raises_instead_of_marking_sandboxes_unreachable():
    spec = load_default()
    spec["writing_model"]["selected"] = "missing-model"
    with patch("sandbox.lifecycle.get_sandboxes") as get_sb:
        with pytest.raises(ValueError, match="Unknown Writing Model 'missing-model'"):
            _apply.apply_to_running(spec)
    get_sb.assert_not_called()


def test_apply_route_returns_per_sandbox_results_and_effects(client):
    infos = [{"id": "sb-1", "name": "dev", "profile": "p", "running": True}]
    payload = json.dumps({
        "ok": True,
        "changed": True,
        "message": "Writing Model selected",
        "applied": ["/etc/claude-code/managed-settings.json", "/run/factory/t3-defaults.json", "writing_model"],
    })
    with patch("sandbox.lifecycle.get_sandboxes", return_value=infos), \
         patch("sandbox.lifecycle.lookup_sandbox", return_value=(_sandbox_with_result(payload), "p", None)):
        response = client.post("/api/agent-config/apply")
    assert response.status_code == 200
    assert response.json() == {"results": [{
        "sandbox": {"id": "sb-1", "name": "dev", "profile": "p"},
        "ok": True,
        "applied": ["/etc/claude-code/managed-settings.json", "/run/factory/t3-defaults.json", "writing_model"],
        "needs_new_session": ["/etc/claude-code/managed-settings.json"],
        "needs_relaunch": [],
        "needs_new_sandbox": ["/run/factory/t3-defaults.json"],
        "message": "Writing Model selected",
    }]}
