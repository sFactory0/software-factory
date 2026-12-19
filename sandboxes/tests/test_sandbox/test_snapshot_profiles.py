"""Fresh and snapshot launches lease provider Sign-ins onto Modal working copies, mounted at each provider home."""

import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from sandbox._launcher_secrets import LaunchSecrets
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from sandbox.snapshots import snapshot_has_t3
from sandbox.sign_in_volumes import working_copies_for_launch
from sign_in_volumes_support import build

pytestmark = pytest.mark.slow_sandbox


PROFILE = "selected-modal-profile"
PREFIXES = {"CODEX_PROFILE_VOLUME_PREFIX": "codex", "CLAUDE_PROFILE_VOLUME_PREFIX": "claude"}
BLOB = {"codex": "/codex-home/auth.json", "claude": "/claude-home/.credentials.json"}


@pytest.fixture
def launch_profiles(tmp_path, monkeypatch):
    sandbox = MagicMock(object_id="sb-new")
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    create = MagicMock(return_value=sandbox)
    monkeypatch.setattr("modal.Sandbox.create", create)
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("modal.Image.from_id", MagicMock())
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _, **kwargs: LaunchSecrets(env={}, secrets=[]))
    monkeypatch.setattr(
        "sandbox.snapshots.get_snapshot",
        lambda image_id, **_kw: {
            "image_id": image_id,
            "launch_config": {
                "vm": False, "memory": None, "modal": False, "sops": False,
                "react_native": False, "metro_port": 8081, "no_cloudflare": False,
                "xfce": False, "xfce_port": 3000, "xfce_password": None,
                "testing": False, "repo": None, "github_branch": None,
            },
        },
    )
    for key, value in PREFIXES.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw:
                        SimpleNamespace(gh_token=None, gh_org_name=None, extra_env=dict(PREFIXES)))
    harness = build(tmp_path, profiles={PROFILE: "dev"})
    launcher = SandboxLauncher(
        client=MagicMock(), repo_root=tmp_path, build_image_fn=MagicMock(), load_pubkey_fn=lambda: "test-key",
        resolve_provenance_fn=lambda _: {},
        working_copies_fn=lambda *args, **kw: working_copies_for_launch(*args, service=harness.service, in_process=True, **kw),
    )
    return SimpleNamespace(launcher=launcher, create=create, sandbox=sandbox, harness=harness, modal=harness.modal)


def volume(setup, provider, label="A"):
    prefix = PREFIXES[f"{provider.upper()}_PROFILE_VOLUME_PREFIX"]
    return setup.modal.volumes[("dev", f"{prefix}-{label.lower()}")]


@pytest.mark.parametrize("from_snapshot", [None, "im-snapshot"])
@pytest.mark.parametrize("available", [(True, True), (True, False), (False, True), (False, False)])
def test_snapshot_and_fresh_launches_attach_available_profiles(launch_profiles, from_snapshot, available):
    setup = launch_profiles
    for provider, selected in zip(("codex", "claude"), available):
        if selected:
            setup.harness.sign_in(provider, "pat@example.test")
    running = setup.launcher.launch(LaunchRequest(
        name="new-sandbox", from_snapshot=from_snapshot, snapshot_has_t3=True, profile=PROFILE,
    ))
    options = setup.create.call_args.kwargs
    for provider, key, selected in (("codex", "CODEX_HOME", available[0]),
                                     ("claude", "CLAUDE_CONFIG_DIR", available[1])):
        assert getattr(running.response, f"{provider}_profile") == ("A" if selected else None)
        home = f"/root/.{provider}-profile"
        if selected:
            slot = volume(setup, provider)
            assert options["env"][key] == home
            assert options["env"][f"{provider.upper()}_PROFILE"] == "A"
            assert options["volumes"][home].sub_path == f"/{provider}-home"
            assert options["volumes"][home].volume is slot
            assert options["tags"][f"{provider}_working_copy"] == running.sandbox_name
            assert BLOB[provider] in slot.files
        else:
            assert home not in options["volumes"]
            assert key not in options["env"]
    assert [row["provider"] for row in running.response.sign_ins] == ["codex", "claude", "antigravity", "opencode"]
    assert all(list(row) == ["provider", "sign_in_id", "name", "reason", "account_id", "account_name", "primary", "instance_id"] for row in running.response.sign_ins)


def test_snapshot_without_t3_does_not_reserve_profiles(launch_profiles):
    setup = launch_profiles
    logs = []
    setup.launcher._emit_log = logs.append
    running = setup.launcher.launch(LaunchRequest(name="plain", from_snapshot="im-snapshot", snapshot_has_t3=False))
    assert any("T3 Code is absent in this snapshot" in line for line in logs)
    assert running.response.t3_port is None and not running.response.t3_persist
    options = setup.create.call_args.kwargs
    assert options["env"]["ENABLE_T3_PERSISTENCE"] == "0"
    assert "/root/.t3-storage" not in options["volumes"]
    assert setup.modal.volumes == {}


def test_snapshot_startup_preserves_t3_only_when_the_saved_image_has_it(tmp_path):
    from sandbox._sandbox_startup import INSTALL_DEFAULTS

    binary = tmp_path / "snapshot" / "opt" / "t3" / "t3"
    script = INSTALL_DEFAULTS.replace("Path('/opt/t3/t3')", f"Path({str(binary)!r})")
    command = "import json, os; print(json.dumps({key: os.environ.get(key) for key in ('ENABLE_T3', 'ENABLE_BROWSER', 'ENABLE_T3_PERSISTENCE', 'T3_PORT', 'T3_USAGE_VOLUME', 'T3_USAGE_URL', 'T3_USAGE_TOKEN', 'T3_USAGE_WRITER_ID')}))"
    env = {
        "PATH": str(tmp_path / "empty-path"), "RESUME_SNAPSHOT": "1",
        "ENABLE_T3": "1", "ENABLE_BROWSER": "1", "ENABLE_T3_PERSISTENCE": "1",
        "T3_PORT": "3775", "T3_USAGE_VOLUME": "t3code-usage-v2",
        "T3_USAGE_URL": "https://factory.example/api/t3-usage",
        "T3_USAGE_TOKEN": "tok", "T3_USAGE_WRITER_ID": "sb-1",
    }
    argv = [sys.executable, "-c", script, "{}", sys.executable, "-c", command]

    absent = subprocess.run(argv, env=env, capture_output=True, text=True, check=True)
    assert json.loads(absent.stdout) == {
        "ENABLE_T3": None, "ENABLE_BROWSER": None, "ENABLE_T3_PERSISTENCE": None,
        "T3_PORT": None, "T3_USAGE_VOLUME": None,
        "T3_USAGE_URL": None, "T3_USAGE_TOKEN": None, "T3_USAGE_WRITER_ID": None,
    }

    binary.parent.mkdir(parents=True)
    binary.touch()
    present = subprocess.run(argv, env=env, capture_output=True, text=True, check=True)
    assert json.loads(present.stdout) == {
        "ENABLE_T3": "1", "ENABLE_BROWSER": "1", "ENABLE_T3_PERSISTENCE": "1",
        "T3_PORT": "3775", "T3_USAGE_VOLUME": "t3code-usage-v2",
        "T3_USAGE_URL": "https://factory.example/api/t3-usage",
        "T3_USAGE_TOKEN": "tok", "T3_USAGE_WRITER_ID": "sb-1",
    }


@pytest.mark.parametrize("from_snapshot", [None, "im-t3-snapshot"])
def test_launch_configures_t3_without_minting_a_pairing_link(
    launch_profiles, monkeypatch, from_snapshot,
):
    setup = launch_profiles
    tunnel = SimpleNamespace(url="https://t3.example")
    setup.sandbox.tunnels.return_value = {3775: tunnel}
    setup_calls = []
    setup.launcher._emit_log = lambda _: None

    probe = MagicMock(side_effect=RuntimeError("probe timeout"))
    if from_snapshot:
        probe.side_effect = None
        probe.return_value = True
        monkeypatch.setattr("sandbox.launcher._sandbox_has_t3", probe)
    else:
        monkeypatch.setattr("sandbox.launcher._sandbox_has_t3", probe)

    def record_setup(*args):
        setup_calls.append(args)
        from sandbox.t3 import configure_t3
        return configure_t3(*args)

    monkeypatch.setattr("sandbox.launcher._configure_t3", record_setup)
    apply_on_launch = MagicMock()
    monkeypatch.setattr("sandbox.writing_model.apply_on_launch", apply_on_launch)
    record_connection = MagicMock()
    monkeypatch.setattr("sandbox.lifecycle.record_sandbox_connection_info", record_connection)

    running = setup.launcher.launch(LaunchRequest(
        name="paired", from_snapshot=from_snapshot, snapshot_has_t3=True,
    ))

    assert running.response.t3_url == tunnel.url
    assert running.response.t3_pair_url is None
    assert running.response.t3_qr_code is None
    assert running.response.t3_port == 3775
    assert setup_calls == [(setup.sandbox, tunnel.url, running.sandbox_name)]
    apply_on_launch.assert_called_once()
    assert apply_on_launch.call_args.args[0] is setup.sandbox
    assert callable(apply_on_launch.call_args.args[2])
    assert record_connection.call_args.kwargs["has_t3"] is True
    assert record_connection.call_args.kwargs["t3_pair_url"] is None
    if from_snapshot:
        probe.assert_called_once_with(setup.sandbox)
    else:
        probe.assert_not_called()


@pytest.mark.parametrize(("record", "expected"), [
    ({"image_id": "legacy", "t3": False, "t3_port": 4100}, None),
    ({"image_id": "unknown", "has_t3": None}, None),
    ({"image_id": "known-plain", "has_t3": False}, False),
    ({"image_id": "known-t3", "has_t3": True}, True),
])
def test_snapshot_metadata_t3_presence_is_optional_for_legacy_records(monkeypatch, record, expected):
    monkeypatch.setattr("sandbox.snapshots.get_snapshot", lambda image_id: record)
    assert snapshot_has_t3(record["image_id"]) is expected


@pytest.mark.parametrize("failure", ["claude-staging", "sandbox-creation"])
def test_failed_snapshot_launch_gives_back_new_copies(launch_profiles, monkeypatch, failure):
    setup = launch_profiles
    setup.harness.sign_in("codex", "pat@example.test")
    setup.harness.sign_in("claude", "pat@example.test")
    if failure == "claude-staging":
        from sandbox.sign_in_volumes import _claim

        original = _claim.stage

        def refuse_claude(volume, layout, files):
            if layout.provider == "claude":
                raise RuntimeError("staging failed")
            return original(volume, layout, files)

        monkeypatch.setattr("sandbox.sign_in_volumes._claim.stage", refuse_claude)
    else:
        setup.create.side_effect = RuntimeError("creation failed")
    with pytest.raises(RuntimeError, match="failed"):
        setup.launcher.launch(LaunchRequest(name="new-sandbox", from_snapshot="im-snapshot",
                                          snapshot_has_t3=True, profile=PROFILE))
    for provider in ("codex", "claude"):
        assert volume(setup, provider).files == {}
        assert [row["eligible"] for row in setup.harness.signs.eligibility(provider)] == [True]
    if failure == "claude-staging":
        setup.create.assert_not_called()



def test_a_named_sign_in_is_the_one_a_snapshot_launch_leases(launch_profiles):
    setup = launch_profiles
    first = setup.harness.sign_in("codex", "a@example.test")
    setup.harness.sign_in("codex", "b@example.test")
    running = setup.launcher.launch(LaunchRequest(
        name="pinned", from_snapshot="im-snapshot", snapshot_has_t3=True, profile=PROFILE, sign_ins={"codex": first}))
    assert running.response.sign_ins[0]["sign_in_id"] == first
    assert [row["provider"] for row in running.response.sign_ins] == ["codex", "claude", "antigravity", "opencode"]
    assert list(running.response.sign_ins[0]) == ["provider", "sign_in_id", "name", "reason", "account_id", "account_name", "primary", "instance_id"]
