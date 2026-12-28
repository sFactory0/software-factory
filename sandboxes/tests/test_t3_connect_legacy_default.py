"""Legacy T3 Connect links stored as ``default`` survive a configured Modal Profile."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import modal
import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.profiles import ProfileConfigError, clear_client_cache
from sandbox.t3_connect import _state, request_link, status
from sandbox.t3_connect._models import ConnectState, LinkRecord
from sandbox.t3_connect._profiles import resolve_link_profile
from sandbox.t3_connect._routes import create_router
from sandbox.t3_connect._sandbox import SandboxAdapter
from sandbox.t3_connect._worker import ConnectWorker

pytestmark = pytest.mark.slow_sandbox

WORK_TOML = '[work]\ntoken_id = "ak-work"\ntoken_secret = "as-work"\n'


@pytest.fixture
def modal_env(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "0")
    monkeypatch.delenv("MODAL_PROFILE", raising=False)
    monkeypatch.setenv("MODAL_TOKENS", "")
    config = tmp_path / ".modal.toml"
    monkeypatch.setenv("MODAL_CONFIG_PATH", str(config))
    clear_client_cache()
    from_env = MagicMock(name="from_env", return_value="environment-client")
    from_credentials = MagicMock(
        name="from_credentials",
        side_effect=lambda token_id, token_secret: f"client:{token_id}:{token_secret}",
    )
    monkeypatch.setattr(modal.Client, "from_env", from_env)
    monkeypatch.setattr(modal.Client, "from_credentials", from_credentials)
    yield SimpleNamespace(config=config, from_env=from_env, from_credentials=from_credentials)
    clear_client_cache()


def _signed_in_store(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    _state.modify(store, lambda _: ConnectState(
        account_user_id="user-1", account_email="a@example.test",
        access_token="secret-access", refresh_token="secret-refresh",
        token_expires_at=4_000_000_000,
    ))
    return store


def _seed_links(store, *links):
    _state.modify(store, lambda state: state.model_copy(update={"links": list(links)}))


class FakeProtocol:
    relay_url = "https://relay.example.test"

    def __init__(self):
        self.deleted = []

    def delete_link(self, _token, environment_id):
        self.deleted.append(environment_id)


class ScriptedSandbox:
    def __init__(self, *, running=True, output='{"ok": true}'):
        self.running = running
        self.output = output

    def poll(self):
        return None if self.running else 1

    def exec(self, *args, **kwargs):
        del args, kwargs
        proc = MagicMock(name="proc")
        proc.stdout.read.return_value = self.output
        proc.wait.return_value = 0
        return proc


def test_resolve_link_profile_uses_first_configured_when_active_name_is_not_configured(
    modal_env, monkeypatch,
):
    modal_env.config.write_text(
        WORK_TOML + '[other]\ntoken_id = "ak-other"\ntoken_secret = "as-other"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("MODAL_PROFILE", "ghost")

    assert resolve_link_profile("default") == "work"


def test_resolve_link_profile_falls_back_when_active_name_lookup_raises(modal_env, monkeypatch):
    modal_env.config.write_text(WORK_TOML, encoding="utf-8")

    def raise_config_error():
        raise ProfileConfigError("active profile lookup failed")

    monkeypatch.setattr("sandbox.t3_connect._profiles.get_active_profile_name", raise_config_error)

    assert resolve_link_profile("default") == "work"


def test_worker_migrates_a_legacy_linked_profile_and_keeps_the_link(tmp_path, modal_env):
    modal_env.config.write_text(WORK_TOML, encoding="utf-8")
    store = _signed_in_store(tmp_path)
    _seed_links(store, LinkRecord(
        sandbox_id="sb-1", profile="default", status="linked", desired=True,
        remote_id="env-1", environment_id="env-1",
    ))
    before = _state.read(store).links[0]
    protocol = FakeProtocol()
    with patch("modal.Sandbox.from_id", return_value=ScriptedSandbox()) as from_id:
        ConnectWorker(store, protocol, SandboxAdapter()).step()

    link = _state.read(store).links[0]
    assert (link.profile, link.status, link.desired) == ("work", "linked", True)
    assert (link.generation, link.updated_at, link.remote_id, link.environment_id) == (
        before.generation, before.updated_at, "env-1", "env-1",
    )
    assert protocol.deleted == []
    assert from_id.call_args.kwargs["client"] == "client:ak-work:as-work"
    modal_env.from_credentials.assert_called_once_with("ak-work", "as-work")
    modal_env.from_env.assert_not_called()


def test_worker_cleans_up_a_legacy_default_link_through_the_configured_profile(tmp_path, modal_env):
    modal_env.config.write_text(WORK_TOML, encoding="utf-8")
    store = _signed_in_store(tmp_path)
    _seed_links(store, LinkRecord(
        sandbox_id="sb-1", profile="default", status="unlinking", desired=False,
        remote_id="env-1", environment_id="env-1",
    ))
    protocol = FakeProtocol()
    sandbox = ScriptedSandbox(output='{"ok": true}')
    with patch("modal.Sandbox.from_id", return_value=sandbox) as from_id:
        worker = ConnectWorker(store, protocol, SandboxAdapter())
        worker.step()
        worker.step()

    link = _state.read(store).links[0]
    assert (link.profile, link.status, link.desired) == ("work", "unlinked", False)
    assert protocol.deleted == ["env-1"]
    assert from_id.call_args.kwargs["client"] == "client:ak-work:as-work"
    modal_env.from_credentials.assert_called_once_with("ak-work", "as-work")
    modal_env.from_env.assert_not_called()


def test_service_normalizes_a_legacy_default_link_and_request(tmp_path, modal_env):
    modal_env.config.write_text(WORK_TOML, encoding="utf-8")
    store = _signed_in_store(tmp_path)
    _seed_links(store, LinkRecord(
        sandbox_id="sb-1", profile="default", status="linked", desired=True,
        remote_id="env-1", environment_id="env-1",
    ))

    view = request_link(store, "sb-1", "work", False)
    created = request_link(store, "sb-2", "default", True)

    assert (view["profile"], view["desired"]) == ("work", False)
    assert (created["profile"], created["status"]) == ("work", "linking")
    link = _state.read(store).links[0]
    assert (link.profile, link.desired, link.status) == ("work", False, "unlinking")


@pytest.mark.parametrize("payload_profile", ["work", "default"])
def test_route_unlinks_a_legacy_default_link(tmp_path, modal_env, payload_profile):
    modal_env.config.write_text(WORK_TOML, encoding="utf-8")
    store = _signed_in_store(tmp_path)
    _seed_links(store, LinkRecord(
        sandbox_id="sb-1", profile="default", name="demo", status="linked", desired=True,
        remote_id="env-1", environment_id="env-1",
    ))
    app = FastAPI()
    app.include_router(create_router(lambda: store))
    with patch("sandbox.lifecycle.lookup_sandbox",
               return_value=(SimpleNamespace(name="demo"), "work", None)) as lookup:
        response = TestClient(app).post(
            "/api/sandboxes/sb-1/t3-connect",
            json={"enabled": False, "profile": payload_profile},
        )

    assert response.status_code == 200
    assert (response.json()["profile"], response.json()["desired"]) == ("work", False)
    link = _state.read(store).links[0]
    assert (link.profile, link.desired, link.status) == ("work", False, "unlinking")
    assert lookup.call_args.kwargs["profile"] == "work"


def test_a_literal_default_profile_is_not_treated_as_legacy(tmp_path, modal_env):
    modal_env.config.write_text(
        WORK_TOML + 'active = true\n[default]\ntoken_id = "ak-default"\ntoken_secret = "as-default"\n',
        encoding="utf-8",
    )
    store = _signed_in_store(tmp_path)
    _seed_links(store, LinkRecord(
        sandbox_id="sb-1", profile="default", status="linked", desired=True,
        remote_id="env-1", environment_id="env-1",
    ))
    sandbox = ScriptedSandbox()
    with patch("modal.Sandbox.from_id", return_value=sandbox) as from_id:
        ConnectWorker(store, FakeProtocol(), SandboxAdapter()).step()

    link = _state.read(store).links[0]
    assert link.profile == "default"
    assert from_id.call_args.kwargs["client"] == "client:ak-default:as-default"
    modal_env.from_credentials.assert_called_once_with("ak-default", "as-default")
    modal_env.from_env.assert_not_called()
    assert status(store)["links"][0]["profile"] == "default"
