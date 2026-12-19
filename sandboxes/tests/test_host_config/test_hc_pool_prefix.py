"""Sign-in working-Volume prefixes (ADR 0130, decision 9): on by default, imported once, locked while a copy uses one."""

import logging
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from host_config_support import reopen
from sandbox.apps._store import set_default_store
from sandbox.host_config import Rejected, Unavailable, _pool_prefix, pool_prefix
from sandbox.host_config._pool_prefix import DEFAULT_PREFIXES, LOCKED
from sandbox.host_config._transfer import exportable_keys
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def host(monkeypatch, config):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    set_default_store(config.store)
    yield config
    set_default_store(None)


@pytest.fixture
def existing(monkeypatch):
    """Whether a working copy is in use under the pool's current prefix, and every question asked."""
    state = SimpleNamespace(answer=False, asked=[], error=None)

    def in_use(provider, prefix):
        state.asked.append((provider, prefix))
        if state.error:
            raise state.error
        return state.answer

    monkeypatch.setattr(_pool_prefix, "copies_in_use", in_use)
    return state


def test_a_fresh_install_has_a_default_prefix_for_each_provider(host):
    assert pool_prefix("codex") == DEFAULT_PREFIXES["codex"] == "factory-codex"
    assert pool_prefix("claude") == DEFAULT_PREFIXES["claude"] == "factory-claude"
    view = host.view("codex_pool_prefix")
    assert (view["value"], view["source"], view["section"]) == ("factory-codex", "default", "providers")


def test_an_existing_installs_prefix_is_imported_exactly_and_never_replaced_by_the_default(host, monkeypatch):
    monkeypatch.setenv("CODEX_PROFILE_VOLUME_PREFIX", "our_codex.profiles")
    assert pool_prefix("codex") == "our_codex.profiles"
    monkeypatch.delenv("CODEX_PROFILE_VOLUME_PREFIX")
    assert reopen(host).resolve("codex_pool_prefix") == "our_codex.profiles"
    assert host.view("codex_pool_prefix")["source"] == "imported"
    assert pool_prefix("claude") == "factory-claude"


def test_a_prefix_is_a_setting_a_settings_export_never_carries(config):
    names = {key.name for key in exportable_keys(config)}
    assert not names & {"codex_pool_prefix", "claude_pool_prefix"}


@pytest.mark.parametrize("bad", ["", "   ", "has space", "slash/name", "-leading", "x" * 62, "line\nbreak"])
def test_an_unusable_prefix_is_refused_before_any_check(host, existing, bad):
    with pytest.raises(Rejected):
        host.save("codex_pool_prefix", bad)
    assert existing.asked == [] and pool_prefix("codex") == "factory-codex"


def test_the_prefix_is_editable_until_a_sign_in_exists(host, existing):
    host.save("codex_pool_prefix", "my-pool")
    assert existing.asked == [("codex", "factory-codex")]
    assert pool_prefix("codex") == "my-pool"
    assert host.remove("codex_pool_prefix") is True
    assert pool_prefix("codex") == "factory-codex"


def test_once_a_sign_in_exists_a_change_is_refused_with_a_clear_message_and_nothing_changes(host, existing):
    host.save("claude_pool_prefix", "before")
    existing.answer = True
    with pytest.raises(Rejected) as raised:
        host.save("claude_pool_prefix", "after")
    assert str(raised.value) == LOCKED and "orphan" in LOCKED
    with pytest.raises(Rejected):
        host.remove("claude_pool_prefix")
    assert reopen(host).resolve("claude_pool_prefix") == "before"


def test_saving_the_same_prefix_is_allowed_while_locked(host, existing):
    existing.answer = True
    assert host.save("codex_pool_prefix", "factory-codex")["value"] == "factory-codex"


def test_an_unreadable_modal_leaves_the_prefix_unchanged_without_leaking_the_error(host, existing):
    existing.error = Unavailable("Modal could not be asked.")
    with pytest.raises(Unavailable):
        host.save("codex_pool_prefix", "other")
    assert pool_prefix("codex") == "factory-codex"


def test_the_lock_holds_over_http_too(host, existing, monkeypatch, caplog):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    host.save("codex_pool_prefix", "stored-prefix")
    existing.answer = True
    with caplog.at_level(logging.DEBUG), TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        refused = client.put("/api/host-config/codex_pool_prefix", json={"value": "secret-looking-new-prefix"})
        assert refused.status_code == 422 and refused.json()["detail"] == LOCKED
        assert "secret-looking-new-prefix" not in refused.text
        assert client.delete("/api/host-config/codex_pool_prefix").status_code == 422
        existing.answer = False
        assert client.put("/api/host-config/codex_pool_prefix", json={"value": "now-free"}).status_code == 200
    assert "secret-looking-new-prefix" not in caplog.text


# -- the check against the Factory Host's working copies ------------------------------------------------------------

def _copy_on(database, provider: str, volume: str, profile: str = "work") -> None:
    """A working copy on a slot Volume, as a launch records it. No Modal call is involved."""
    from sandbox.sign_in_volumes import _schema

    database.register_schema(_schema.SCHEMA_NAME, _schema.SCHEMA_SQL)
    with database.transaction() as conn:
        _schema.insert(conn, {
            "lease_token": f"token-{volume}", "provider": provider, "environment": "dev", "slot": volume[-1].upper(),
            "modal_profile": profile, "volume": volume, "sign_in_id": "sign-in-1", "sandbox_name": "sandbox-1",
            "sandbox_app": "repo", "sandbox_id": None, "bound": 0, "held": 0, "created": 0.0,
        })


def test_no_working_copy_means_the_prefix_is_editable(host):
    assert _pool_prefix.copies_in_use("codex", "factory-codex") is False


def test_a_working_copy_under_the_prefix_locks_it(host):
    _copy_on(host.store.database, "codex", "factory-codex-a")
    assert _pool_prefix.copies_in_use("codex", "factory-codex") is True
    assert _pool_prefix.copies_in_use("codex", "other-prefix") is False


def test_another_providers_working_copy_does_not_lock_this_prefix(host):
    _copy_on(host.store.database, "claude", "factory-claude-c")
    assert _pool_prefix.copies_in_use("codex", "factory-claude") is False


def test_an_unreadable_store_is_unknown_and_never_repeats_the_error(host, monkeypatch):
    def broken(database, provider, prefix):
        raise RuntimeError("database at /private/path is locked")

    monkeypatch.setattr("sandbox.sign_in_volumes.in_use_under", broken)
    with pytest.raises(Unavailable) as raised:
        _pool_prefix.prefix_guard("codex")(current="factory-codex", new="other")
    assert "/private/path" not in str(raised.value)
