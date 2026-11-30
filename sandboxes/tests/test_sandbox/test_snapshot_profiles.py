"""Fresh and snapshot launches claim provider profiles through the shared Profile Pool."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from profile_pool_support import ABSENT, OWNER, MemoryBackend
from sandbox.apps._store import FactoryStateStore
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from sandbox.profile_pool import sandbox_claims
from sandbox.profile_pool._launch import LocalTransport


@pytest.fixture
def launch_profiles(tmp_path, monkeypatch):
    sandbox = MagicMock(object_id="sb-new")
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    create = MagicMock(return_value=sandbox)
    monkeypatch.setattr("modal.Sandbox.create", create)
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("modal.Image.from_id", MagicMock())
    install_runtime = MagicMock(side_effect=lambda image: image)
    monkeypatch.setattr("shared.t3_runtime.install_t3_runtime", install_runtime)
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _: [])
    config = {"CODEX_PROFILE_VOLUME_PREFIX": "codex", "CLAUDE_PROFILE_VOLUME_PREFIX": "claude"}
    for key, value in config.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw:
                        SimpleNamespace(gh_token=None, extra_env=config))
    backend = MemoryBackend(profiles={"selected-modal-profile": "dev"}, active="selected-modal-profile")
    backend.default_liveness = ABSENT
    store = FactoryStateStore(tmp_path)
    store.profile_backend = backend
    transports = {provider: LocalTransport(store.profile_pool(provider)) for provider in ("codex", "claude")}
    for transport in transports.values():
        transport.pool.status({})
    launcher = SandboxLauncher(
        repo_root=tmp_path, build_image_fn=MagicMock(), load_pubkey_fn=lambda: "test-key",
        resolve_provenance_fn=lambda _: {},
        sandbox_claims_fn=lambda *args, **kw: sandbox_claims(
            *args, backend=backend, transport_for=lambda adapter, config: transports[adapter.name], **kw),
    )
    return SimpleNamespace(launcher=launcher, create=create, backend=backend, store=store, transports=transports, install_runtime=install_runtime)


def volume(setup, provider, label="A"):
    return setup.backend.volumes[("selected-modal-profile", "dev", f"{provider}-{label.lower()}")]


@pytest.mark.parametrize("from_snapshot", [None, "im-snapshot"])
@pytest.mark.parametrize("available", [(True, True), (True, False), (False, True), (False, False)])
def test_snapshot_and_fresh_launches_attach_available_profiles(launch_profiles, from_snapshot, available):
    setup = launch_profiles
    for provider, selected in zip(("codex", "claude"), available):
        if not selected:
            for label in ("A", "C"):
                setup.store.profile_pool(provider).begin_login({}, label)
    running = setup.launcher.launch(LaunchRequest(
        name="new-sandbox", from_snapshot=from_snapshot, t3=True, no_t3_persist=True,
        profile="selected-modal-profile",
    ))
    options = setup.create.call_args.kwargs
    assert setup.install_runtime.call_count == int(from_snapshot is not None)
    for provider, key, selected in (("codex", "CODEX_HOME", available[0]),
                                     ("claude", "CLAUDE_CONFIG_DIR", available[1])):
        assert getattr(running.response, f"{provider}_profile") == ("A" if selected else None)
        home = f"/root/.{provider}-profile"
        saved = volume(setup, provider)
        if selected:
            assert options["env"][key] == home
            assert options["env"][f"{provider.upper()}_PROFILE"] == "A"
            assert saved.mounts == [{"sub_path": f"/{provider}-home"}]
            assert options["volumes"][home] is saved
            assert options["tags"][f"{provider}_attempt"] == running.sandbox_name
            assert json.loads(saved.files[OWNER]) == {
                "name": running.sandbox_name, "app": running.app_name, "id": "sb-new",
            }
        else:
            assert home not in options["volumes"]
            assert key not in options["env"]
            assert OWNER not in saved.files


def test_snapshot_without_t3_does_not_reserve_profiles(launch_profiles):
    setup = launch_profiles
    setup.launcher.launch(LaunchRequest(name="plain", from_snapshot="im-snapshot", t3=False))
    setup.install_runtime.assert_not_called()
    for provider in ("codex", "claude"):
        assert OWNER not in volume(setup, provider).files
        assert not volume(setup, provider).mounts


@pytest.mark.parametrize("failure", ["claude-reservation", "sandbox-creation"])
def test_failed_snapshot_launch_releases_new_claims(launch_profiles, monkeypatch, failure):
    setup = launch_profiles
    if failure == "claude-reservation":
        monkeypatch.setattr(setup.transports["claude"], "reserve", MagicMock(side_effect=RuntimeError("reservation failed")))
    else:
        setup.create.side_effect = RuntimeError("creation failed")
    with pytest.raises(RuntimeError, match="failed"):
        setup.launcher.launch(LaunchRequest(name="new-sandbox", from_snapshot="im-snapshot",
                                          t3=True, no_t3_persist=True))
    for provider in ("codex", "claude"):
        assert OWNER not in volume(setup, provider).files
    if failure == "claude-reservation":
        setup.create.assert_not_called()
