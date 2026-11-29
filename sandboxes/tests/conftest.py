"""Keep unit tests out of operator HTTP endpoints, Codex profiles, and host SQLite state."""

from unittest.mock import patch

import pytest

from sandbox.apps._store import set_default_store


@pytest.fixture(autouse=True)
def isolate_factory_state_db(tmp_path, monkeypatch):
    """Redirects default SQLite persistence away from ~/.modal/factory-state during pytest."""
    monkeypatch.setenv("FACTORY_STATE_DB_PATH", str(tmp_path / "factory.db"))
    set_default_store(None)
    yield
    set_default_store(None)


@pytest.fixture(autouse=True)
def block_unmocked_http():
    # A local .env once made a missing-endpoint test provision a real sandbox.
    # Explicit HTTP mocks still override this guard inside individual tests.
    with patch("urllib.request.urlopen", side_effect=AssertionError(
        "Unit test attempted an unmocked HTTP request; inject a transport adapter."
    )):
        yield


@pytest.fixture(autouse=True)
def mock_codex_profile_assignment():
    with patch("sandbox.launcher.prepare_profile", return_value=None) as prepare:
        yield prepare
