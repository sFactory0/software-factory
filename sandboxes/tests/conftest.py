"""Keep unit tests out of operator HTTP endpoints, provider profiles, and host SQLite state."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import modal.config
import pytest

from sandbox import host_ssh
from sandbox.apps._store import set_default_store
from sandbox.profiles import clear_client_cache


@pytest.fixture(autouse=True)
def isolate_factory_state_db(tmp_path, monkeypatch):
    """Redirects default SQLite persistence away from ~/.modal/factory-state during pytest."""
    monkeypatch.setenv("FACTORY_STATE_DB_PATH", str(tmp_path / "factory.db"))
    for key in (
        "MODAL_SANDBOX_ENDPOINT_URL",
        "MODAL_PROFILE",
        "MODAL_TOKENS",
        "MODAL_TOKEN_ID",
        "MODAL_TOKEN_SECRET",
        "MODAL_ENVIRONMENT",
        "FACTORY_BACKEND_LOCAL",
        "APPS_BASE_DOMAIN",
        "WEB_UI_USERNAME",
        "WEB_UI_PASSWORD",
        "T3_USAGE_SECRET",
        "T3_USAGE_URL",
        "T3_USAGE_TOKEN",
        "T3_USAGE_WRITER_ID",
        "EXA_API_KEY",
        "CONTEXT7_API_KEY",
        *host_ssh.ALL_NAMES,
    ):
        monkeypatch.delenv(key, raising=False)
    set_default_store(None)
    yield
    set_default_store(None)


# Pinned to modal 1.7.1, the release this suite runs against (pyproject allows modal>=1.6.4). The SDK parses
# ~/.modal.toml once, at import, into the private modal.config._user_config, which Client.from_env() reads. Setting it
# fails loudly if a release renames it; re-check this isolation whenever the SDK changes.
@pytest.fixture(autouse=True)
def isolate_modal_configuration(tmp_path, monkeypatch):
    """No host Modal configuration reaches a unit test: the file it would read is absent, the SDK's parsed copy is
    empty, no client cached by another test survives, and the environment client is a fresh synthetic stand-in (tests
    that exercise its failure patch `Client.from_env` themselves). A test that needs a Modal Profile fakes one."""
    monkeypatch.setenv("MODAL_CONFIG_PATH", str(tmp_path / "absent-modal.toml"))
    monkeypatch.setattr(modal.config, "_user_config", {})
    # Unnamed launches, probes and snapshots resolve the environment client when no Modal Profile is configured.
    monkeypatch.setattr(modal.Client, "from_env", lambda: MagicMock(name="environment-client"))
    clear_client_cache()
    yield
    clear_client_cache()


@pytest.fixture(autouse=True)
def block_unmocked_http():
    # A local .env once made a missing-endpoint test provision a real sandbox.
    # Explicit HTTP mocks still override this guard inside individual tests.
    error = AssertionError("Unit test attempted an unmocked HTTP request; inject a transport adapter.")
    with (
        patch("urllib.request.urlopen", side_effect=error),
        patch("httpx.HTTPTransport.handle_request", side_effect=error),
        patch("httpx.AsyncHTTPTransport.handle_async_request", side_effect=error),
    ):
        yield


@pytest.fixture(autouse=True)
def pinned_factory_host(tmp_path_factory, monkeypatch):
    """Every Factory Host SSH command needs a pinned key. Unit tests use a fixed file and never reach the store."""
    path = tmp_path_factory.mktemp("pinned-known-hosts") / "known_hosts"  # not tmp_path: tests list that directory
    path.write_text("")
    monkeypatch.setattr("sandbox.host_key.ensure_known_hosts", lambda config: path)
    return path


@pytest.fixture(autouse=True)
def factory_reservation_ledger(tmp_path_factory, monkeypatch):
    """Unit tests never reach the Factory Host reservation ledger. Each test gets a private local ledger (ADR 0188)."""
    from sandbox.factory_reservations import LEDGER_FILE, ReservationLedger
    from sandbox.factory_reservations import _cli, _remote

    monkeypatch.delenv("FACTORY_RESERVATION_ID", raising=False)
    monkeypatch.delenv("FACTORY_RESERVATION_TOKEN", raising=False)
    # Not tmp_path: some tests list that directory, and the ledger must not appear there.
    state = tmp_path_factory.mktemp("factory-reservations")
    monkeypatch.setenv("FACTORY_RESERVATIONS_DIR", str(state))
    ledger = ReservationLedger(state / LEDGER_FILE)
    monkeypatch.setattr(_remote, "resolve_transport", lambda config=None: ledger)
    monkeypatch.setattr(_cli, "resolve_transport", lambda config=None: ledger)
    return ledger


@pytest.fixture(autouse=True)
def mock_profile_claims():
    """Launches in unit tests take no Sign-in working copies; their staging is tested in the working-copy package."""
    no_copies = SimpleNamespace(bind=lambda sandbox_id: None, label=lambda provider: None, report=lambda: [], secrets=[],
                                 instance_plan=lambda: {})
    with (
        patch("sandbox.launcher.working_copies_for_launch", side_effect=lambda *args, **kwargs: nullcontext(no_copies)) as claims,
        patch("sandbox.launcher.mint_launch_usage_env", return_value={}),
    ):
        yield claims


@pytest.fixture(autouse=True)
def mock_launch_skills(monkeypatch):
    """Fresh launches in unit tests inject no Shared Agent Skills unless a test supplies a bundle."""
    from sandbox.skills import SkillsSnapshot

    empty = SkillsSnapshot(repository="fixture/config", branch="main", head_sha="fixture-head", files={})
    for target in (
        "sandbox.launcher.load_skills_for_launch",
        "sandbox.openshell._launch.load_skills_for_launch",
        "sandbox.docker._launch.load_skills_for_launch",
    ):
        monkeypatch.setattr(target, lambda: empty)
    return empty
