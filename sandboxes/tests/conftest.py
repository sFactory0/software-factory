"""Keep unit tests out of operator HTTP endpoints, provider profiles, and host SQLite state."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from profile_pool_support import build_harness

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
def mock_profile_claims():
    """Launches in unit tests claim no Profiles; pool behaviour is tested through the pool itself."""
    with patch("sandbox.launcher.sandbox_claims", side_effect=lambda *args, **kwargs: nullcontext(SimpleNamespace(bind=lambda sandbox_id: None, label=lambda provider: None))) as claims:
        yield claims


@pytest.fixture
def codex_pool(tmp_path, monkeypatch):
    return build_harness("codex", tmp_path, monkeypatch)


@pytest.fixture
def claude_pool(tmp_path, monkeypatch):
    return build_harness("claude", tmp_path, monkeypatch)


@pytest.fixture(params=["codex", "claude"])
def pool(request, tmp_path, monkeypatch):
    """The same Profile Pool behaviour, once per provider."""
    return build_harness(request.param, tmp_path, monkeypatch)
