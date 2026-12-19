import json
from types import SimpleNamespace

import pytest

from sandbox.automation_runtime._credentials import RuntimeCredentials
from sandbox.automation_runtime._run_leases import SignInWait
from sandbox.sign_in_consumers import live_leases
from sandbox.sign_ins import SignIns

pytestmark = pytest.mark.slow_sandbox


CODEX_FILES = {"auth.json": b'{"tokens":{"access_token":"a","refresh_token":"r"}}'}
CLAUDE_FILES = {".credentials.json": b'{"accessToken":"a","refreshToken":"r"}', ".claude.json": b"{}"}


def _signs(tmp_path) -> SignIns:
    return SignIns(str(tmp_path / "factory.sqlite"))


def _ready(signs, provider, name, files, identity="user@example.test"):
    account = signs.create_account(provider, name)
    sign_in_id = account["sign_ins"][0]["id"]
    if provider in ("codex", "claude"):
        attempt = signs.begin_login(sign_in_id)
        signs.publish_login(sign_in_id, attempt["id"], files, identity, identity)
    else:
        signs.set_credentials(sign_in_id, files, identity=identity)
    return sign_in_id


def _saved(signs, sign_in_id, filename) -> bytes:
    """The Factory Host copy of one blob, read through a short lease that is released at once."""
    lease = signs.lease(signs.sign_in(sign_in_id)["provider"], consumer_kind="quota_refresher",
                        consumer_label="test", selection=sign_in_id, ttl_seconds=60)
    try:
        return lease.files[filename]
    finally:
        lease.release()


def _factory_store(tmp_path):
    from sandbox.agent_config._core import load_default

    return SimpleNamespace(db_path=str(tmp_path / "factory.sqlite"), get_agent_config=lambda: (load_default(), []))


def test_stages_only_available_entries_and_preserves_selection(tmp_path):
    signs = _signs(tmp_path)
    codex = _ready(signs, "codex", "A", CODEX_FILES)
    task = SimpleNamespace(models=[
        {"provider": "codex", "sign_in_id": codex, "model": "asked-model", "options": {"reasoningEffort": "high"}},
        {"provider": "claude", "sign_in_id": "missing", "model": "claude-requested", "options": {}},
    ])
    state = tmp_path / "run-state"
    with RuntimeCredentials(_factory_store(tmp_path), task, "run-1", state, 300) as credentials:
        settings = json.loads((state / "t3/userdata/settings.json").read_text())
        assert settings["providerInstances"]["host-" + codex] == {
            "driver": "codex", "enabled": True, "usageAccess": "allowed", "config": {"binaryPath": "/usr/local/bin/codex",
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
    assert signs.sign_in(codex)["state"] == "ready"
    assert signs.eligibility("codex")[0]["eligible"] is True


def test_run_receives_compiled_effective_spec_including_managed_settings(tmp_path, monkeypatch):
    from sandbox.agent_config._compiler import (
        CLAUDE_PATH, CLAUDE_SETTINGS_PATH, CODEX_PATH, compile_files,
    )
    from sandbox.apps._store import FactoryStateStore

    factory = FactoryStateStore(root_dir=tmp_path / "factory")
    spec, _ = factory.get_agent_config()
    spec["t3"]["default_thread_env_mode"] = "local"
    factory.save_agent_config({"t3": spec["t3"]})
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
        assert "providerInstanceId" not in expected[CLAUDE_PATH]
        settings = json.loads((state / "t3/userdata/settings.json").read_text())
        assert settings["defaultThreadEnvMode"] == "local"
        assert settings["favorites"] == effective["t3"]["favorites"]
        assert "writingModelEntry" not in settings
        opencode_config = state / "agent-defaults/root/.config/opencode/opencode.json"
        assert opencode_config.read_text() == expected[
            "/root/.config/opencode/opencode.json"]
        assert all(path.stat().st_mode & 0o777 == 0o644 for path in (
            state / "agent-defaults/etc/codex/config.toml",
            state / "agent-defaults/etc/claude-code/CLAUDE.md",
            state / "agent-defaults/etc/claude-code/managed-settings.json",
            opencode_config,
        ))
    assert len(replace_calls) == 5


def test_run_scoped_roles_override_the_shared_spec_and_lease_both_signins(tmp_path):
    from sandbox.agent_config._core import load_default
    from sandbox.automations._models import ModelSelection

    signs = _signs(tmp_path)
    codex = _ready(signs, "codex", "A", CODEX_FILES)
    claude = _ready(signs, "claude", "B", CLAUDE_FILES)
    spec = load_default()
    factory = SimpleNamespace(db_path=str(tmp_path / "factory.sqlite"), get_agent_config=lambda: (spec, []))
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
        assert "claude-subagent" in codex_defaults
        assert f'"providerInstanceId":"host-{claude}"' in codex_defaults
        assert "gpt-6-luna" not in codex_defaults
        creds.save()  # the runtime stopped and its rotations are saved; an unsaved exit would hold both leases
    assert signs.eligibility("codex")[0]["eligible"] is True
    assert signs.eligibility("claude")[0]["eligible"] is True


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
    assert runtime._mount(runtime.state / "stage-home", "/home/automation") in stage_args
    assert stage_args[stage_args.index("--memory") + 1] == "3g"
    assert "NODE_OPTIONS=--max-old-space-size=2048" in stage_args
    assert stage_args[stage_args.index("HOME=/home/automation") - 1] == "--env"


def test_a_malformed_saved_auth_holds_the_lease_and_publishes_nothing(tmp_path):
    signs = _signs(tmp_path)
    codex = _ready(signs, "codex", "A", CODEX_FILES)
    task = SimpleNamespace(models=[{"provider": "codex", "sign_in_id": codex, "model": "m", "options": {}}])
    state = tmp_path / "state"
    with RuntimeCredentials(_factory_store(tmp_path), task, "run-1", state, 300) as credentials:
        (state / "profiles" / codex / "auth.json").write_text("{}")
        with pytest.raises(ValueError, match="incomplete"):
            credentials.save()

    assert [state for state, _ in live_leases(signs, consumer_kind="automation_run", external_ref="run-1")] == ["held"]
    assert signs.sign_in(codex)["state"] == "unknown"
    signs.recover(codex)  # the operator's step; the stored copy is still the one published before the run
    assert _saved(signs, codex, "auth.json") == CODEX_FILES["auth.json"]


def test_a_symlinked_auth_file_is_refused_before_anything_is_published(tmp_path):
    signs = _signs(tmp_path)
    codex = _ready(signs, "codex", "A", CODEX_FILES)
    task = SimpleNamespace(models=[{"provider": "codex", "sign_in_id": codex, "model": "m", "options": {}}])
    state = tmp_path / "state"
    with RuntimeCredentials(_factory_store(tmp_path), task, "run-1", state, 300) as credentials:
        auth = state / "profiles" / codex / "auth.json"
        auth.unlink()
        outside = tmp_path / "outside"
        outside.write_text('{"tokens":{"access_token":"new","refresh_token":"r2"}}')
        auth.symlink_to(outside)
        with pytest.raises(ValueError, match="unsafe"):
            credentials.save()

    signs.recover(codex)
    assert b"new" not in _saved(signs, codex, "auth.json")


def test_a_recovering_run_reattaches_its_own_lease_and_no_other_run_can_take_it(tmp_path):
    signs = _signs(tmp_path)
    sign_in = _ready(signs, "codex", "A", CODEX_FILES)
    task = SimpleNamespace(models=[{"provider": "codex", "sign_in_id": sign_in, "model": "m", "options": {}}])
    state = tmp_path / "state"
    first = RuntimeCredentials(_factory_store(tmp_path), task, "run-1", state, 300).__enter__()
    assert first.selection(task.models[0])["instanceId"] == "host-" + sign_in

    with pytest.raises(SignInWait) as waited:
        RuntimeCredentials(_factory_store(tmp_path), task, "run-2", tmp_path / "other", 300).__enter__()
    assert (waited.value.provider, waited.value.reason) == ("codex", "all_in_use")

    recovered = RuntimeCredentials(_factory_store(tmp_path), task, "run-1", state, 300, recovering=True).__enter__()
    assert recovered.selection(task.models[0])["instanceId"] == "host-" + sign_in
    assert len(live_leases(signs, consumer_kind="automation_run", external_ref="run-1")) == 1
    recovered.settle()
    assert live_leases(signs, consumer_kind="automation_run", external_ref="run-1") == []


def test_recovery_keeps_rotated_credentials_not_yet_saved_by_previous_worker(tmp_path):
    signs = _signs(tmp_path)
    key = _ready(signs, "codex", "A", {"auth.json": b'{"tokens":{"access_token":"old","refresh_token":"r"}}'})
    task = SimpleNamespace(models=[{"provider": "codex", "sign_in_id": key, "model": "m", "options": {}}])
    state = tmp_path / "state"
    RuntimeCredentials(_factory_store(tmp_path), task, "run-1", state, 300).__enter__()
    auth = state / "profiles" / key / "auth.json"
    auth.write_text('{"tokens":{"access_token":"rotated","refresh_token":"new-refresh"}}')

    # The previous worker stopped before its save: its lease is still live, and its staged files are the newest copy.
    with RuntimeCredentials(_factory_store(tmp_path), task, "run-1", state, 300, recovering=True) as recovered:
        assert json.loads(auth.read_text())["tokens"]["access_token"] == "rotated"
        recovered.save()

    assert b"rotated" in _saved(signs, key, "auth.json")


def test_claude_maps_to_t3_driver_and_exhausted_quota_state_is_surfaced(tmp_path):
    from datetime import datetime, timedelta, timezone

    signs = _signs(tmp_path)
    claude = _ready(signs, "claude", "C", CLAUDE_FILES)
    future = datetime.now(timezone.utc) + timedelta(hours=2)
    quota_state = SimpleNamespace(profiles=[
        SimpleNamespace(provider="claude", profile="user@example.test", display_name=None,
                        quota=SimpleNamespace(five_hour=SimpleNamespace(remaining_pct=0, reset_at=future),
                                              weekly=SimpleNamespace(remaining_pct=50, reset_at=future)))
    ])
    task = SimpleNamespace(models=[{"provider": "claude", "sign_in_id": claude, "model": "claude-opus-5-5", "options": {"effort": "high"}}])
    state = tmp_path / "state"
    factory = _factory_store(tmp_path)
    factory.get_quota_state = lambda: quota_state
    with RuntimeCredentials(factory, task, "run-2", state, 300) as creds:
        settings = json.loads((state / "t3/userdata/settings.json").read_text())
        assert settings["providerInstances"]["host-" + claude]["driver"] == "claudeAgent"
        assert creds.quota_key(task.models[0]) in creds.exhausted_quotas


def test_opencode_reuses_the_one_shared_sign_in_and_dispatches_the_variant(tmp_path):
    from sandbox.apps._store import FactoryStateStore

    factory = FactoryStateStore(root_dir=tmp_path / "factory")
    opencode = _ready(SignIns(factory.database), "opencode", "Go", {"key": b"sk-go-test-key-123456"}, identity=None)
    task = SimpleNamespace(models=[{"provider": "opencode", "sign_in_id": opencode,
        "model": "opencode-go/deepseek-v4.1-flash", "options": {"variant": "high"}}])
    state = tmp_path / "run-state"
    with RuntimeCredentials(factory, task, "run-1", state, 300) as credentials:
        settings = json.loads((state / "t3/userdata/settings.json").read_text())
        assert settings["providerInstances"]["opencode"] == {
            "driver": "opencode", "enabled": True, "binaryPath": "/usr/local/bin/opencode"}
        assert credentials.selection(task.models[0]) == {
            "instanceId": "opencode", "model": "opencode-go/deepseek-v4.1-flash",
            "options": {"variant": "high"}}
        env_file = state / "opencode.env"
        assert env_file.read_text() == "OPENCODE_GO_API_KEY=sk-go-test-key-123456\n"
        assert env_file.stat().st_mode & 0o777 == 0o600
        assert (state / "agent-defaults/root/.config/opencode/opencode.json").is_file()
    assert "sk-go-test-key-123456" not in (state / "t3/userdata/settings.json").read_text()
    assert SignIns(factory.database).sign_in(opencode)["state"] == "ready"


def test_missing_opencode_signin_fails_closed_without_substitution(tmp_path):
    from sandbox.apps._store import FactoryStateStore

    factory = FactoryStateStore(root_dir=tmp_path / "factory")
    task = SimpleNamespace(models=[{"provider": "opencode", "sign_in_id": "opencode",
        "model": "opencode-go/deepseek-v4.1-flash", "options": {"variant": "high"}}])
    state = tmp_path / "run-state"
    with RuntimeCredentials(factory, task, "run-1", state, 300) as credentials:
        assert credentials.unavailable == [{"provider": "opencode",
            "sign_in_id": "opencode", "reason": "Saved Sign-in is unavailable"}]
        with pytest.raises(ValueError, match="unavailable"):
            credentials.selection(task.models[0])
        assert not (state / "opencode.env").exists()


def test_docker_start_passes_the_staged_opencode_env_file(tmp_path):
    from sandbox.automation_runtime._docker import RunContainer

    runtime = RunContainer(tmp_path, "2" * 32, host_root=tmp_path)
    runtime.prepare()
    (runtime.state / "opencode.env").write_text("OPENCODE_GO_API_KEY=test\n")
    calls = []
    runtime.inspect = lambda: None
    runtime.make_accessible = lambda: None

    def command(*args, **kwargs):
        calls.append(args)
        return SimpleNamespace(stdout="container-id" if args[0] == "run" else "", returncode=0)

    runtime.command = command
    assert runtime.start("image-digest") == "container-id"
    run_args = calls[-1]
    assert run_args[run_args.index("--env-file") + 1] == str(runtime.state / "opencode.env")
    assert "OPENCODE_CONFIG_DIR=/state/agent-defaults/root/.config/opencode" not in run_args

    config_dir = runtime.state / "agent-defaults/root/.config/opencode"
    config_dir.mkdir(parents=True)
    (config_dir / "opencode.json").write_text("{}")
    assert runtime.start("image-digest") == "container-id"
    run_args = calls[-1]
    assert run_args[run_args.index("OPENCODE_CONFIG_DIR=/state/agent-defaults/root/.config/opencode") - 1] == "--env"
