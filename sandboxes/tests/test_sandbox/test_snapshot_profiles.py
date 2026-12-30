"""Fresh and snapshot launches stage Sign-ins directly inside the Modal sandbox (ADR 0214)."""

import base64
import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from sandbox._launcher_secrets import LaunchSecrets
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from sandbox.modal_signins import modal_sign_ins_for_launch
from sandbox.snapshots import snapshot_has_t3
from sandbox.sign_ins import SignIns
from sandbox.sign_in_consumers import live_leases

pytestmark = pytest.mark.slow_sandbox


PROFILE = "selected-modal-profile"


class FakeSandbox:
    """A Modal sandbox double that records credential files written through the staging helper."""

    def __init__(self, object_id="sb-new"):
        self.object_id = object_id
        self.files: dict[str, tuple[bytes, int]] = {}
        self.launch_env: dict[str, str] = {}
        self.terminated = 0
        self.poll_code = None
        self.tunnels = MagicMock(return_value={})
        self.wait_until_ready = MagicMock()
        self.stderr = MagicMock()
        self.stderr.read.return_value = ""

    def poll(self):
        return self.poll_code

    def terminate(self, *, wait=False):
        self.terminated += 1
        self.poll_code = 0
        return 0

    def exec(self, *args, **kwargs):
        sandbox = self
        from sandbox.modal_signins._providers import FILE_SCRIPT

        class Stdin:
            def __init__(self):
                self.data = ""

            def write(self, value):
                self.data += value

            def write_eof(self):
                pass

            def drain(self):
                pass

        class Stdout:
            def __init__(self):
                self.data = ""

            def read(self):
                return self.data

        class Process:
            def __init__(self):
                self.stdin = Stdin()
                self.stdout = Stdout()
                self.stderr = Stdout()
                self.returncode = 0

            def wait(self):
                return self.returncode

        process = Process()
        if len(args) > 4 and args[2] == FILE_SCRIPT:
            action, path = args[3], args[4]
            if action == "write":
                class WriteProcess(Process):
                    def wait(inner):
                        sandbox.files[path] = (base64.b64decode(inner.stdin.data.strip()), int(args[5]))
                        return 0
                process = WriteProcess()
            elif action == "read":
                from sandbox.modal_signins._providers import SNAPSHOT_SCRUB_MARKER

                if path == SNAPSHOT_SCRUB_MARKER and sandbox.launch_env.get("RESUME_SNAPSHOT") == "1":
                    token = sandbox.launch_env.get("FACTORY_PROVIDER_STAGE_TOKEN") or ""
                    process.stdout.data = base64.b64encode(token.encode()).decode("ascii")
                elif path not in sandbox.files:
                    process.returncode = 1
                    process.stderr.data = "FileNotFoundError"
                else:
                    process.stdout.data = base64.b64encode(sandbox.files[path][0]).decode("ascii")
        elif args[:2] == ("sh", "-c"):
            process.returncode = 1
        return process


class Harness:
    def __init__(self, tmp_path, signs=None):
        self.signs = signs or SignIns(str(tmp_path / "factory.db"))


    def sign_in(self, provider, identity="pat@example.test", name="Work"):
        account = self.signs.create_account(provider, name)
        sign_in_id = account["sign_ins"][0]["id"]
        attempt = self.signs.begin_login(sign_in_id)
        self.signs.publish_login(sign_in_id, attempt["id"], synthetic_files(provider, identity), identity, identity)
        return sign_in_id

    def account_of(self, sign_in_id):
        return self.signs.sign_in(sign_in_id)["account_id"]


def synthetic_files(provider, identity):
    if provider == "codex":
        return {"auth.json": json.dumps({"tokens": {"email": identity}}).encode()}
    return {
        ".credentials.json": json.dumps({"claudeAiOauth": {"accessToken": "synthetic-claude"}}).encode(),
        ".claude.json": json.dumps({"oauthAccount": {"emailAddress": identity}}).encode(),
    }


@pytest.fixture
def launch_profiles(tmp_path, monkeypatch):
    sandbox = FakeSandbox()

    def create_sandbox(*args, **kwargs):
        sandbox.launch_env = dict(kwargs.get("env") or {})
        return sandbox

    create = MagicMock(side_effect=create_sandbox)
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
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw:
                        SimpleNamespace(gh_token=None, gh_org_name=None, extra_env={}))
    harness = Harness(tmp_path)
    launcher = SandboxLauncher(
        client=MagicMock(), repo_root=tmp_path, build_image_fn=MagicMock(), load_pubkey_fn=lambda: "test-key",
        resolve_provenance_fn=lambda _: {},
        modal_sign_ins_fn=lambda *args, **kw: modal_sign_ins_for_launch(*args, signs=harness.signs, in_process=True, **kw),
    )
    return SimpleNamespace(launcher=launcher, create=create, sandbox=sandbox, harness=harness)


@pytest.mark.parametrize("from_snapshot", [None, "im-snapshot"])
@pytest.mark.parametrize("available", [(True, True), (True, False), (False, True), (False, False)])
def test_snapshot_and_fresh_launches_stage_available_profiles_in_the_sandbox(launch_profiles, from_snapshot, available):
    setup = launch_profiles
    selected_ids = {}
    for provider, selected in zip(("codex", "claude"), available):
        if selected:
            selected_ids[provider] = setup.harness.sign_in(provider, "pat@example.test")
    running = setup.launcher.launch(LaunchRequest(
        name="new-sandbox", from_snapshot=from_snapshot, snapshot_has_t3=True, profile=PROFILE,
    ))
    options = setup.create.call_args.kwargs
    assert options["volumes"] == {}
    assert "CODEX_PROFILE" not in options["env"] and "CLAUDE_PROFILE" not in options["env"]
    for provider, key, selected in (("codex", "CODEX_HOME", available[0]),
                                     ("claude", "CLAUDE_CONFIG_DIR", available[1])):
        home = f"/root/.{provider}-profile"
        if selected:
            assert options["env"][key] == home
            filenames = ("auth.json",) if provider == "codex" else (".credentials.json", ".claude.json")
            for filename in filenames:
                content, mode = setup.sandbox.files[f"{home}/{filename}"]
                assert mode == 0o600 and content
        else:
            assert key not in options["env"]
            assert not any(path.startswith(home) for path in setup.sandbox.files)
    if any(available):
        assert "/root/.factory-providers-ready" in setup.sandbox.files
        assert options["env"]["FACTORY_PROVIDER_STAGE_TOKEN"] == setup.sandbox.files["/root/.factory-providers-ready"][0].decode()
    else:
        assert "/root/.factory-providers-ready" not in setup.sandbox.files
        assert "FACTORY_PROVIDER_STAGE" not in options["env"]
    plan = json.loads(base64.b64decode(options["env"]["FACTORY_PROVIDER_PLAN_B64"]))
    assert plan["providers"]["codex"]["enabled"] is available[0]
    assert plan["providers"]["codex"]["setup"] == ("existing" if available[0] else "managed")
    assert plan["providers"]["claude"]["enabled"] is available[1]
    assert plan["providers"]["claude"]["setup"] == ("existing" if available[1] else "managed")
    assert [row["provider"] for row in running.response.sign_ins] == ["codex", "claude", "antigravity", "opencode"]
    assert all(list(row) == ["provider", "sign_in_id", "name", "reason", "account_id", "account_name", "primary", "instance_id"] for row in running.response.sign_ins)
    for provider, selected in zip(("codex", "claude"), available):
        if selected:
            assert setup.harness.signs.eligibility(provider)[0]["eligible"] is False
    for state, lease in live_leases(setup.harness.signs, consumer_kind="modal_sandbox", external_ref="sb-new"):
        assert state == "active"
        lease.release()


def test_three_selected_accounts_stage_each_in_its_own_home(launch_profiles):
    setup = launch_profiles
    accounts = []
    for name in ("Work", "Personal", "Third"):
        sign_in_id = setup.harness.sign_in("codex", f"{name.lower()}@example.test", name=name)
        accounts.append(setup.harness.account_of(sign_in_id))
    running = setup.launcher.launch(LaunchRequest(
        name="three-accounts", from_snapshot="im-snapshot", snapshot_has_t3=True, profile=PROFILE,
        sign_ins={"codex": accounts},
    ))
    assert [path for path in setup.sandbox.files if path.startswith("/root/.codex-profile")] == [
        "/root/.codex-profile/auth.json",
        "/root/.codex-profile-2/auth.json",
        "/root/.codex-profile-3/auth.json",
    ]
    rows = [row for row in running.response.sign_ins if row["provider"] == "codex"]
    assert [row["instance_id"] for row in rows] == ["codex", "codex-personal", "codex-third"]
    plan = json.loads(base64.b64decode(setup.create.call_args.kwargs["env"]["FACTORY_PROVIDER_PLAN_B64"]))
    assert [entry["home"] for entry in plan["accounts"]["codex"]] == ["/root/.codex-profile-2", "/root/.codex-profile-3"]
    assert len(live_leases(setup.harness.signs, consumer_kind="modal_sandbox", external_ref="sb-new")) == 3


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
    assert setup.sandbox.files == {}


def test_snapshot_startup_preserves_t3_only_when_the_saved_image_has_it(tmp_path):
    from sandbox._sandbox_startup import RESTORE_INSTALL_DEFAULTS

    binary = tmp_path / "snapshot" / "opt" / "t3" / "t3"
    script = (
        RESTORE_INSTALL_DEFAULTS
        .replace("Path('/opt/t3/t3')", f"Path({str(binary)!r})")
        .replace("['factory-provider-scrub', '/root']", f"['factory-provider-scrub', {str(tmp_path / 'scrub-root')!r}]")
        .replace("Path('/root/.factory-snapshot-scrubbed')", f"Path({str(tmp_path / 'scrubbed')!r})")
    )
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
        from sandbox.modal_signins import _providers

        original = _providers.write_file

        def refuse_claude(sandbox, path, content, mode=0o600):
            if "/.claude-profile/" in path:
                raise RuntimeError("staging failed")
            return original(sandbox, path, content, mode)

        monkeypatch.setattr("sandbox.modal_signins._providers.write_file", refuse_claude)
    else:
        setup.create.side_effect = RuntimeError("creation failed")
    with pytest.raises(RuntimeError, match="failed"):
        setup.launcher.launch(LaunchRequest(name="new-sandbox", from_snapshot="im-snapshot",
                                          snapshot_has_t3=True, profile=PROFILE))
    for provider in ("codex", "claude"):
        assert [row["eligible"] for row in setup.harness.signs.eligibility(provider)] == [True]
    if failure == "claude-staging":
        assert setup.sandbox.terminated == 1
        assert "/root/.factory-providers-ready" not in setup.sandbox.files
    else:
        setup.create.assert_called_once()



def test_a_named_sign_in_is_the_one_a_snapshot_launch_leases(launch_profiles):
    setup = launch_profiles
    first = setup.harness.sign_in("codex", "a@example.test")
    setup.harness.sign_in("codex", "b@example.test")
    running = setup.launcher.launch(LaunchRequest(
        name="pinned", from_snapshot="im-snapshot", snapshot_has_t3=True, profile=PROFILE, sign_ins={"codex": first}))
    assert running.response.sign_ins[0]["sign_in_id"] == first
    assert [row["provider"] for row in running.response.sign_ins] == ["codex", "claude", "antigravity", "opencode"]
    assert list(running.response.sign_ins[0]) == ["provider", "sign_in_id", "name", "reason", "account_id", "account_name", "primary", "instance_id"]
