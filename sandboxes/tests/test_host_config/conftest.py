"""Isolated host state; nothing here reaches the network."""

import pytest

from host_config_support import FakeVerify, registry_with_credential
from sandbox.apps._store import FactoryStateStore
from sandbox.host_config import HostConfig

SEED_VARIABLES = (
    "DEFAULT_GIT_NAME", "DEFAULT_GIT_EMAIL", "DEFAULT_TIMEZONE", "MODAL_SANDBOX_TUNNEL_DOMAIN",
    "CLOUDFLARE_TUNNEL_DOMAIN", "SSH_AUTHORIZED_KEY", "TEST_TOKEN", "FACTORY_BACKEND_LOCAL",
    "GH_TOKEN", "GITHUB_TOKEN", "GH_ORG_NAME", "GH_ORG",
    "CLOUDFLARE_TUNNEL_TOKEN", "AGE_PRIVATE_KEY", "SOPS_AGE_KEY", "STAGING_AGE_PRIVATE_KEY", "RESOURCE_PLANE_ADMIN_TOKEN", "DB_HOST_ADMIN_TOKEN",
    "RESOURCE_PLANE_DOMAIN", "DB_HOST_DOMAIN", "APPS_BASE_DOMAIN",
    "CODEX_PROFILE_VOLUME_PREFIX", "CLAUDE_PROFILE_VOLUME_PREFIX", "CODEX_STATUS_SECRET", "CLAUDE_STATUS_SECRET",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for variable in SEED_VARIABLES:
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture
def verify():
    return FakeVerify()


@pytest.fixture
def registry(verify, monkeypatch):
    """The real registry plus one credential; installed as the default so routes and launches use it too."""
    registry = registry_with_credential(verify)
    monkeypatch.setattr("sandbox.host_config._service.REGISTRY", registry)
    return registry


@pytest.fixture
def config(tmp_path, registry):
    return HostConfig(FactoryStateStore(tmp_path))



@pytest.fixture
def modal_env(monkeypatch):
    """No Modal variable from the machine reaches a test, and nothing a test sets outlives it."""
    for variable in ("MODAL_TOKENS", "MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "MODAL_ENVIRONMENT", "MODAL_PROFILE",
                     "CODEX_PROFILE_VOLUME_PREFIX", "CLAUDE_PROFILE_VOLUME_PREFIX"):
        # setenv first, so that the teardown also removes a value the code under test sets.
        monkeypatch.setenv(variable, "")
        monkeypatch.delenv(variable)


@pytest.fixture
def verifier():
    from modal_profile_support import FakeVerifier
    return FakeVerifier()


@pytest.fixture
def probe():
    from modal_profile_support import FakeProbe
    return FakeProbe()


@pytest.fixture
def profiles(tmp_path, modal_env, verifier, probe):
    from sandbox.host_config import ModalProfiles
    return ModalProfiles(FactoryStateStore(tmp_path), verifier=verifier, probe=probe, environ={})
