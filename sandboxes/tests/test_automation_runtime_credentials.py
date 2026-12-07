import json
import sqlite3
from types import SimpleNamespace

import pytest

from sandbox.automation_runtime._credentials import RuntimeCredentials
from sandbox.host_signins import HostSignInStore


def _ready(store, provider, name, files):
    row = store.create(provider, name)
    attempt = store.begin_attempt(row["id"])
    store.publish_login(row["id"], attempt["id"], files, None)
    return row["id"]


def _factory_store(store):
    from sandbox.agent_config._core import load_default

    return SimpleNamespace(db_path=store.path, get_agent_config=lambda: (load_default(), []))


def test_stages_only_available_entries_and_preserves_selection(tmp_path):
    store = HostSignInStore(str(tmp_path / "factory.sqlite"))
    codex = _ready(store, "codex", "A", {"auth.json": b'{"tokens":{"access_token":"a","refresh_token":"r"}}'})
    task = SimpleNamespace(models=[
        {"provider": "codex", "sign_in_id": codex, "model": "asked-model", "options": {"reasoningEffort": "high"}},
        {"provider": "claude", "sign_in_id": "missing", "model": "claude-requested", "options": {}},
    ])
    state = tmp_path / "run-state"
    with RuntimeCredentials(_factory_store(store), task, "run-1", state, 300) as credentials:
        settings = json.loads((state / "t3/userdata/settings.json").read_text())
        assert settings["providerInstances"]["host-" + codex] == {
            "driver": "codex", "enabled": True, "config": {"binaryPath": "/usr/local/bin/codex",
            "setupMode": "existing", "homePath": f"/state/profiles/{codex}"},
        }
        assert settings["providerInstances"]["opencode"]["enabled"] is False
        assert credentials.selection(task.models[0]) == {
            "instanceId": "host-" + codex, "model": "asked-model", "options": {"reasoningEffort": "high"},
        }
        assert credentials.unavailable == [{"provider": "claude", "sign_in_id": "missing", "reason": "Saved Sign-in is unavailable"}]
        assert (state / "profiles" / codex / "auth.json").stat().st_mode & 0o777 == 0o600
        credentials.save()
    assert (state / "profiles" / codex / "auth.json").exists()


def test_run_receives_compiled_effective_spec_including_managed_settings(tmp_path, monkeypatch):
    from sandbox.agent_config._compiler import (
        CLAUDE_PATH, CLAUDE_SETTINGS_PATH, CODEX_PATH, compile_files,
    )
    from sandbox.apps._store import FactoryStateStore

    factory = FactoryStateStore(root_dir=tmp_path / "factory")
    spec, _ = factory.get_agent_config()
    spec["subagents"]["roles"]["default"]["delegate"]["model"] = "stored-custom-model"
    spec["subagents"]["force_subagent_model"] = "off"
    spec["t3"]["default_thread_env_mode"] = "local"
    factory.save_agent_config({"subagents": spec["subagents"], "t3": spec["t3"]})
    effective, _ = factory.get_agent_config()
    expected = compile_files(effective)
    state = tmp_path / "run-state"
    replace_calls = []
    original_replace = __import__("os").replace

    def observe_replace(source, destination):
        replace_calls.append((source, destination))
        original_replace(source, destination)

    monkeypatch.setattr("sandbox.automation_runtime._credentials.os.replace", observe_replace)
    with RuntimeCredentials(factory, SimpleNamespace(models=[]), "run-1", state, 300):
        assert (state / "agent-defaults/etc/codex/config.toml").read_text() == expected[CODEX_PATH]
        assert (state / "agent-defaults/etc/claude-code/CLAUDE.md").read_text() == expected[CLAUDE_PATH]
        assert (state / "agent-defaults/etc/claude-code/managed-settings.json").read_text() == expected[CLAUDE_SETTINGS_PATH]
        assert json.loads((state / "agent-defaults/etc/claude-code/managed-settings.json").read_text()) == {"env": {}}
        assert "stored-custom-model" in expected[CLAUDE_PATH]
        settings = json.loads((state / "t3/userdata/settings.json").read_text())
        assert settings["defaultThreadEnvMode"] == "local"
        assert settings["favorites"] == [
            {"provider": "opencode", "model": "opencode-go/deepseek-v4.1-flash"}
        ]
        assert "writingModelEntry" not in settings
        assert all(path.stat().st_mode & 0o777 == 0o644 for path in (
            state / "agent-defaults/etc/codex/config.toml",
            state / "agent-defaults/etc/claude-code/CLAUDE.md",
            state / "agent-defaults/etc/claude-code/managed-settings.json",
        ))
    assert len(replace_calls) == 4


def test_run_scoped_roles_override_staged_delegation_defaults_and_lease_both_signins(tmp_path):
    from types import SimpleNamespace

    from sandbox.agent_config._core import load_default
    from sandbox.automations._models import ModelSelection

    store = HostSignInStore(str(tmp_path / "factory.sqlite"))
    codex = _ready(store, "codex", "A", {"auth.json": b'{"tokens":{"access_token":"a","refresh_token":"r"}}'})
    claude = _ready(store, "claude", "B", {".credentials.json": b'{"accessToken":"a","refreshToken":"r"}',
                                           ".claude.json": b"{}"})
    spec = load_default()
    # A later shared-settings change is only a default; the saved run keeps its choice.
    spec["subagents"]["roles"]["default"]["delegate"]["model"] = "changed-after-run"
    factory = SimpleNamespace(db_path=store.path, get_agent_config=lambda: (spec, []))
    orchestrator = ModelSelection(provider="codex", sign_in_id=codex, model="gpt-orchestrator",
                                  options={"reasoningEffort": "high"})
    subagent = ModelSelection(provider="claude", sign_in_id=claude, model="claude-subagent",
                              options={"effort": "xhigh"})
    run = SimpleNamespace(orchestrator=orchestrator, subagent=subagent)
    state = tmp_path / "run-state"

    with RuntimeCredentials(factory, SimpleNamespace(models=[]), "run-1", state, 300, run=run) as creds:
        assert creds.selection(orchestrator)["model"] == "gpt-orchestrator"
        assert creds.selection(subagent)["options"] == {"effort": "xhigh"}
        settings = json.loads((state / "t3/userdata/settings.json").read_text())
        assert settings["providerInstances"]["host-" + codex]["enabled"] is True
        assert settings["providerInstances"]["host-" + claude]["enabled"] is True
        codex_defaults = (state / "agent-defaults/etc/codex/config.toml").read_text()
        claude_defaults = (state / "agent-defaults/etc/claude-code/CLAUDE.md").read_text()
        assert "claude-subagent" in codex_defaults
        assert f'"providerInstanceId":"host-{claude}"' in codex_defaults
        assert "gpt-6-luna" not in codex_defaults
        assert "changed-after-run" not in codex_defaults
        assert "gpt-6-luna" not in claude_defaults
        assert "changed-after-run" not in claude_defaults
        assert "claude-haiku-5-5" not in claude_defaults
        assert "claude-subagent" in claude_defaults

    # The shared spec object stays the default authority; the run only compiled a copy.
    assert spec["subagents"]["roles"]["default"]["delegate"]["model"] == "changed-after-run"


def test_runtime_mounts_compiled_files_read_only_at_compiler_paths(tmp_path):
    from sandbox.automation_runtime._credentials import RUN_DEFAULT_FILES
    from sandbox.automation_runtime._docker import RunContainer

    runtime = RunContainer(tmp_path, "1" * 32, host_root=tmp_path)
    runtime.prepare()
    for relative in RUN_DEFAULT_FILES.values():
        path = runtime.state / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("compiled default")
    calls = []
    runtime.inspect = lambda: None
    runtime.make_accessible = lambda: None

    def command(*args, **kwargs):
        calls.append(args)
        return SimpleNamespace(stdout="container-id" if args[0] == "run" else "", returncode=0)

    runtime.command = command
    assert runtime.start("image-digest") == "container-id"
    run_args = calls[-1]
    for destination, relative in RUN_DEFAULT_FILES.items():
        expected = runtime._mount(runtime.state / relative, destination) + ",readonly"
        assert expected in run_args


def test_verification_stage_uses_a_disposable_executable_home(tmp_path):
    from sandbox.automation_runtime._docker import RunContainer

    runtime = RunContainer(tmp_path, "1" * 32, host_root=tmp_path)
    runtime.prepare()
    calls = []

    def command(*args, **_kwargs):
        calls.append(args)
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    runtime.command = command
    result = runtime.stage("image", ["true"])

    assert result.returncode == 0
    stage_args = calls[0]
    assert "/tmp:rw,noexec,nosuid,nodev,size=256m" in stage_args
    assert "/home/automation:rw,exec,nosuid,nodev,size=256m,uid=10001,gid=10001" in stage_args
    second_env = stage_args.index("--env", stage_args.index("--env") + 1)
    assert stage_args[second_env + 1] == "HOME=/home/automation"


def test_save_rejects_missing_malformed_or_symlinked_auth_without_publishing(tmp_path):
    store = HostSignInStore(str(tmp_path / "factory.sqlite"))
    codex = _ready(store, "codex", "A", {"auth.json": b'{"tokens":{"access_token":"a","refresh_token":"r"}}'})
    task = SimpleNamespace(models=[{"provider": "codex", "sign_in_id": codex, "model": "m", "options": {}}])
    state = tmp_path / "state"
    with RuntimeCredentials(_factory_store(store), task, "run-1", state, 300) as credentials:
        auth = state / "profiles" / codex / "auth.json"
        auth.write_text("{}")
        with pytest.raises(ValueError, match="incomplete"):
            credentials.save()
        auth.unlink()
        outside = tmp_path / "outside"
        outside.write_text('{"tokens":{"access_token":"new","refresh_token":"r2"}}')
        auth.symlink_to(outside)
        with pytest.raises(ValueError, match="unsafe"):
            credentials.save()
    with sqlite3.connect(store.path) as db:
        assert "new" not in db.execute("SELECT credentials FROM host_signins WHERE id=?", (codex,)).fetchone()[0]


def test_host_signin_reservation_can_be_reattached_only_by_same_run(tmp_path):
    store = HostSignInStore(str(tmp_path / "factory.sqlite"))
    sign_in = _ready(store, "codex", "A", {"auth.json": b'{"tokens":{"access_token":"a","refresh_token":"r"}}'})
    with sqlite3.connect(store.path) as db:
        assert "reservation_owner" in {row[1] for row in db.execute("PRAGMA table_info(host_signins)")}
    token, _, ready, reattached = store.credentials(sign_in, 300, "run-1")
    assert ready
    assert not reattached
    token2, _, _, reattached = store.credentials(sign_in, 300, "run-1")
    assert token2 == token and reattached
    with pytest.raises(RuntimeError, match="reserved"):
        store.credentials(sign_in, 300, "run-2")
    store.release(sign_in, token)


def test_recovery_keeps_rotated_credentials_not_yet_saved_by_previous_worker(tmp_path):
    store = HostSignInStore(str(tmp_path / "factory.sqlite"))
    key = _ready(store, "codex", "A", {"auth.json": b'{"tokens":{"access_token":"old","refresh_token":"r"}}'})
    task = SimpleNamespace(models=[{"provider": "codex", "sign_in_id": key, "model": "m", "options": {}}])
    state = tmp_path / "state"
    first = RuntimeCredentials(_factory_store(store), task, "run-1", state, 300).__enter__()
    auth = state / "profiles" / key / "auth.json"
    auth.write_text('{"tokens":{"access_token":"rotated","refresh_token":"new-refresh"}}')
    try:
        with RuntimeCredentials(_factory_store(store), task, "run-1", state, 300) as recovered:
            assert json.loads(auth.read_text())["tokens"]["access_token"] == "rotated"
            recovered.save()
    finally:
        first.__exit__(None, None, None)
    with sqlite3.connect(store.path) as db:
        saved = db.execute("SELECT credentials FROM host_signins WHERE id=?", (key,)).fetchone()[0]
    assert "rotated" in saved


def test_claude_maps_to_t3_driver_and_exhausted_quota_state_is_surfaced(tmp_path):
    from datetime import datetime, timedelta, timezone
    store = HostSignInStore(str(tmp_path / "factory.sqlite"))
    claude = _ready(store, "claude", "C", {".credentials.json": b'{"accessToken":"a","refreshToken":"r"}', ".claude.json": b"{}"})
    future = datetime.now(timezone.utc) + timedelta(hours=2)
    quota_state = SimpleNamespace(profiles=[
        SimpleNamespace(provider="claude", profile=claude, display_name=None,
                        quota=SimpleNamespace(five_hour=SimpleNamespace(remaining_pct=0, reset_at=future),
                                              weekly=SimpleNamespace(remaining_pct=50, reset_at=future)))
    ])
    task = SimpleNamespace(models=[{"provider": "claude", "sign_in_id": claude, "model": "claude-opus-5-5", "options": {"effort": "high"}}])
    state = tmp_path / "state"
    factory = _factory_store(store)
    factory.get_quota_state = lambda: quota_state
    with RuntimeCredentials(factory, task, "run-2", state, 300) as creds:
        settings = json.loads((state / "t3/userdata/settings.json").read_text())
        assert settings["providerInstances"]["host-" + claude]["driver"] == "claudeAgent"
        assert creds.quota_key(task.models[0]) in creds.exhausted_quotas

