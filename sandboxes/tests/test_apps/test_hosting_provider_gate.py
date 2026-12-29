"""The local gate for an Antigravity Factory App boot: a fresh boot needs an eligible Sign-in, read from the unified store."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from sandbox.apps import FactoryStateStore
from sandbox.apps._hosting import _boot_new
from sandbox.sign_ins import SignIns

MESSAGE = "Antigravity sign-in is required. Sign in under Settings → Providers, then retry the launch."


class _BootReached(Exception):
    """Raised by the patched store once the provider gate has let the boot through."""


def _boot(store, provider="antigravity"):
    launch_fn, terminate, record_progress = MagicMock(), MagicMock(), MagicMock()
    app, launch = SimpleNamespace(provider=provider), SimpleNamespace(request_id="req_1")
    with pytest.raises(_BootReached):
        _boot_new(
            store=store, app=app, launch=launch, launch_fn=launch_fn, terminate_quietly=terminate,
            log_cb=None, record_progress=record_progress,
        )
    return launch_fn, terminate, record_progress


@pytest.fixture
def store(tmp_path, monkeypatch):
    store = FactoryStateStore(root_dir=tmp_path)
    monkeypatch.setattr(store, "begin_booting_sandbox", MagicMock(side_effect=_BootReached))
    return store


def test_a_local_antigravity_boot_without_a_ready_sign_in_is_refused_before_booting(monkeypatch, store):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    SignIns(store.database).create_account("antigravity", "Google")  # an unsigned Sign-in is not eligible
    launch_fn, terminate, record_progress = MagicMock(), MagicMock(), MagicMock()

    with pytest.raises(ValueError) as caught:
        _boot_new(
            store=store, app=SimpleNamespace(provider="antigravity"), launch=SimpleNamespace(request_id="req_1"),
            launch_fn=launch_fn, terminate_quietly=terminate, log_cb=None, record_progress=record_progress,
        )

    assert str(caught.value) == MESSAGE
    assert store.begin_booting_sandbox.call_count == 0
    assert launch_fn.call_count == 0 and terminate.call_count == 0 and record_progress.call_count == 0


def test_a_local_antigravity_boot_passes_the_gate_with_an_eligible_sign_in(tmp_path, monkeypatch, store):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    signs = SignIns(store.database)
    card = signs.create_account("antigravity", "Google")
    blob = json.dumps({
        "access_token": "synthetic-access", "refresh_token": "synthetic-refresh", "expires_at": 9_999_999_999,
        "client_id": "synthetic-client", "client_secret": "synthetic-secret",
    }).encode("utf-8")
    signs.set_credentials(card["sign_ins"][0]["id"], {"credentials.json": blob}, identity="google-sub")

    _boot(store)

    assert store.begin_booting_sandbox.call_count == 1


def test_the_gate_does_not_apply_to_another_provider_or_to_a_remote_launch(tmp_path, monkeypatch, store):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    _boot(store, provider="codex")
    assert store.begin_booting_sandbox.call_count == 1

    monkeypatch.delenv("FACTORY_BACKEND_LOCAL")
    store.begin_booting_sandbox.reset_mock()
    _boot(store, provider="antigravity")
    assert store.begin_booting_sandbox.call_count == 1
