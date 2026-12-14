"""Two isolated hosts with no network; the login gate is reset around every test."""

import pytest

from ct_support import FAST_CRYPTO, PASSPHRASE, REAL_CRYPTO, Host, registry
from sandbox.apps._store import set_default_store
from sandbox.credentials_transfer import LOGIN_GATE

SEED_VARIABLES = (
    "MODAL_TOKENS", "MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "MODAL_ENVIRONMENT", "GH_TOKEN", "GITHUB_TOKEN", "GH_ORG_NAME", "GH_ORG",
    "OPENCODE_GO_API_KEY", "ANTIGRAVITY_TOKENS", "TEST_TOKEN", "CODEX_STATUS_SECRET", "CLAUDE_STATUS_SECRET", "FACTORY_BACKEND_LOCAL",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.setattr(FAST_CRYPTO, "_files", {})
    for variable in SEED_VARIABLES:
        # Set then delete, so the test's end puts back "absent" even when the code under test sets the variable
        # (a Modal Profile change copies the default profile into the process environment).
        monkeypatch.setenv(variable, "x")
        monkeypatch.delenv(variable)
    monkeypatch.setenv("ANTIGRAVITY_TOKENS", "[]")
    LOGIN_GATE.reset()
    yield
    LOGIN_GATE.reset()


@pytest.fixture
def keys(monkeypatch):
    built = registry()
    monkeypatch.setattr("sandbox.host_config._service.REGISTRY", built)
    return built


@pytest.fixture
def source(tmp_path, keys):
    return Host(tmp_path / "source", keys).fill()


@pytest.fixture
def target(tmp_path, keys):
    return Host(tmp_path / "target", keys)


@pytest.fixture
def make_host(tmp_path, keys):
    return lambda name: Host(tmp_path / name, keys)


@pytest.fixture(scope="session")
def shared_export(tmp_path_factory):
    """The real export of one filled source host, made once per session. Only the immutable ciphertext is shared."""
    built = registry()
    with pytest.MonkeyPatch.context() as patch:
        for variable in SEED_VARIABLES:
            # Set then delete, as clean_env does, so the restore at exit also removes anything the export sets.
            patch.setenv(variable, "x")
            patch.delenv(variable)
        patch.setenv("ANTIGRAVITY_TOKENS", "[]")
        patch.setattr("sandbox.host_config._service.REGISTRY", built)
        host = Host(tmp_path_factory.mktemp("shared-export") / "source", built).fill()
        return host.transfer(REAL_CRYPTO).export_file(PASSPHRASE)
