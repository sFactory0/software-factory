"""Launch secrets, Builder model choices, and the Writing Model gate follow the host sign-in on the Factory Host."""

from unittest.mock import MagicMock

import pytest

from opencode_support import KEY, OTHER
from sandbox._launcher_secrets import LaunchSecrets, build_sandbox_secrets
from sandbox.apps import LaunchCoordinator
from sandbox.apps._store import set_default_store
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from sandbox.opencode import signing_key
from sandbox.writing_model._catalog import writing_model_options


@pytest.fixture
def host(service, monkeypatch):
    """The Factory Host: FACTORY_BACKEND_LOCAL is set and the default store is the isolated one."""
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    set_default_store(service.store)
    yield service
    set_default_store(None)


@pytest.fixture
def dotenv(tmp_path):
    path = tmp_path / ".env"
    path.write_text("OPENCODE_GO_API_KEY=old-dotenv-key\nGH_ORG_NAME=acme\n")
    return path


def secrets(dotenv, **options):
    built = build_sandbox_secrets(dotenv, **options)
    return built.env


def test_host_launch_overrides_dotenv_and_environment_with_the_store_key(host, dotenv, monkeypatch):
    monkeypatch.setenv("OPENCODE_GO_API_KEY", "old-process-key")
    host.set_key(KEY)
    assert secrets(dotenv, host_opencode=True)["OPENCODE_GO_API_KEY"] == KEY
    assert secrets(dotenv, host_opencode=True)["GH_ORG_NAME"] == "acme"
    missing = dotenv.with_name("absent.env")  # no dotenv: the process-environment passthrough is overridden too
    assert secrets(missing, host_opencode=True)["OPENCODE_GO_API_KEY"] == KEY
    host.set_key(OTHER)
    assert secrets(dotenv, host_opencode=True)["OPENCODE_GO_API_KEY"] == OTHER


def test_host_launch_removes_a_stale_key_after_removal_and_logs_a_warning(host, dotenv, monkeypatch):
    host.set_key(KEY)
    host.remove()
    monkeypatch.setenv("OPENCODE_GO_API_KEY", "old-process-key")
    logs = []
    data = secrets(dotenv, host_opencode=True, log_cb=logs.append)
    assert "OPENCODE_GO_API_KEY" not in data and data["GH_ORG_NAME"] == "acme"
    assert len(logs) == 1 and "OpenCode sign-in required" in logs[0] and "continue" in logs[0]
    only_key = dotenv.with_name("only.env")
    only_key.write_text("OPENCODE_GO_API_KEY=old-dotenv-key\n")
    assert build_sandbox_secrets(only_key, host_opencode=True).secrets == []
    environment = secrets(dotenv.with_name("absent.env"), host_opencode=True)
    assert "OPENCODE_GO_API_KEY" not in environment


def test_a_first_launch_imports_the_environment_key_once_and_a_later_removal_sticks(host, dotenv, monkeypatch):
    monkeypatch.setenv("OPENCODE_GO_API_KEY", KEY)
    assert secrets(dotenv, host_opencode=True)["OPENCODE_GO_API_KEY"] == KEY
    host.remove()
    assert "OPENCODE_GO_API_KEY" not in secrets(dotenv, host_opencode=True)


def test_non_host_launches_and_launches_without_the_flag_keep_the_environment(host, dotenv, monkeypatch):
    host.set_key(KEY)
    assert secrets(dotenv)["OPENCODE_GO_API_KEY"] == "old-dotenv-key"  # a local CLI launch
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL")
    assert secrets(dotenv, host_opencode=True)["OPENCODE_GO_API_KEY"] == "old-dotenv-key"


def launch_options(monkeypatch, tmp_path, request, *, on_host):
    captured = []
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("modal.Image.from_id", MagicMock())
    monkeypatch.setattr("modal.Sandbox.create", MagicMock(side_effect=RuntimeError("stop after secrets")))
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw: MagicMock(gh_token=None, extra_env={}))
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _, **kw: captured.append(kw) or LaunchSecrets(env={}, secrets=[]))
    if request.from_snapshot:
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
    if on_host:
        monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    launcher = SandboxLauncher(repo_root=tmp_path, build_image_fn=MagicMock(), load_pubkey_fn=lambda: "key",
                               resolve_provenance_fn=lambda _: {})
    with pytest.raises(RuntimeError, match="stop after secrets"):
        launcher.launch(request)
    return captured[0]


@pytest.mark.parametrize("request_args, on_host, opencode, antigravity", [
    ({}, True, True, True),
    ({}, False, False, False),
    ({"from_snapshot": "im-snapshot"}, True, True, False),
])
def test_host_opencode_follows_snapshots_but_antigravity_tokens_stay_captured(
    monkeypatch, tmp_path, request_args, on_host, opencode, antigravity,
):
    options = launch_options(monkeypatch, tmp_path, LaunchRequest(name="box", **request_args), on_host=on_host)
    assert bool(options.get("host_opencode")) is opencode
    assert bool(options.get("host_antigravity")) is antigravity


def models(store, env):
    coordinator = LaunchCoordinator(store=store, env=env)
    return [m.provider for m in coordinator.list_available_models()]


def test_builder_offers_opencode_from_the_environment_off_the_host(service):
    assert "opencode" not in models(service.store, {})
    assert "opencode" in models(service.store, {"OPENCODE_GO_API_KEY": KEY})
    service.set_key(KEY)  # a saved sign-in is irrelevant off the host
    assert "opencode" not in models(service.store, {})


def test_builder_offers_opencode_on_the_host_only_with_a_saved_sign_in(host):
    assert "opencode" not in models(host.store, {"OPENCODE_GO_API_KEY": KEY})  # variable alone no longer gates
    host.set_key(KEY)
    assert "opencode" in models(host.store, {})
    option = next(m for m in LaunchCoordinator(store=host.store, env={}).list_available_models() if m.provider == "opencode")
    assert (option.model, option.label) == ("default", "OpenCode · Default")
    host.remove()
    assert "opencode" not in models(host.store, {"OPENCODE_GO_API_KEY": KEY})


def test_builder_gate_for_the_other_providers_is_unchanged(host):
    env = {"CODEX_PROFILE_VOLUME_PREFIX": "p", "CLAUDE_PROFILE_VOLUME_PREFIX": "p"}
    assert models(host.store, env)[-2:] == ["codex", "claudeAgent"]


def option_ids(store, env, selected="antigravity-hydrogen"):
    return {o.id: o for o in writing_model_options(env, store, selected)}


def test_writing_model_gate_uses_the_environment_off_the_host(service):
    assert "opencode-go-deepseek" not in option_ids(service.store, {})
    offered = option_ids(service.store, {"OPENCODE_GO_API_KEY": KEY})
    assert "opencode-mimo-free" not in offered
    assert offered["opencode-go-deepseek"].issues_ready is True
    assert "OpenCode Go sign-in" in offered["opencode-go-deepseek"].issues_detail
    service.set_key(KEY)
    assert "opencode-go-deepseek" not in option_ids(service.store, {})


def test_writing_model_gate_uses_the_saved_sign_in_on_the_host(host):
    assert "opencode-go-deepseek" not in option_ids(host.store, {"OPENCODE_GO_API_KEY": KEY})
    host.set_key(KEY)
    offered = option_ids(host.store, {})
    assert "opencode-mimo-free" not in offered
    go_offered = offered["opencode-go-deepseek"]
    assert go_offered.issues_ready is True and go_offered.provider == "opencode"
    assert "OpenCode Go sign-in" in go_offered.issues_detail
    host.remove()
    # A saved selection stays visible but unready once the sign-in is gone.
    stale_go = option_ids(host.store, {"OPENCODE_GO_API_KEY": KEY}, selected="opencode-go-deepseek")["opencode-go-deepseek"]
    assert stale_go.issues_ready is False and "Not configured" in stale_go.issues_detail


def test_signing_key_reads_the_host_store_and_the_environment_off_it(host, service, monkeypatch):
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    assert signing_key({"OPENCODE_GO_API_KEY": KEY}, service.store) == KEY
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    assert signing_key({"OPENCODE_GO_API_KEY": KEY}, host.store) is None
    host.set_key(KEY)
    assert signing_key({}, host.store) == KEY
    host.remove()
    assert signing_key({}, host.store) is None
