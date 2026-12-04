"""An isolated host: its own store, a registry with one credential, and no network."""

import pytest

from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.host_config import HostConfig
from sandbox.settings_transfer import SettingsTransfer
from st_support import registry

SEED_VARIABLES = (
    "DEFAULT_GIT_NAME", "DEFAULT_GIT_EMAIL", "DEFAULT_TIMEZONE", "MODAL_SANDBOX_TUNNEL_DOMAIN",
    "CLOUDFLARE_TUNNEL_DOMAIN", "TEST_TOKEN", "TEST_POOL_PREFIX", "FACTORY_BACKEND_LOCAL",
    "GH_TOKEN", "GITHUB_TOKEN", "GH_ORG_NAME", "GH_ORG",
    "CLOUDFLARE_TUNNEL_TOKEN", "AGE_PRIVATE_KEY", "SOPS_AGE_KEY", "STAGING_AGE_PRIVATE_KEY", "RESOURCE_PLANE_ADMIN_TOKEN", "DB_HOST_ADMIN_TOKEN",
    "RESOURCE_PLANE_DOMAIN", "DB_HOST_DOMAIN", "APPS_BASE_DOMAIN",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for variable in SEED_VARIABLES:
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture
def host_registry(monkeypatch):
    built = registry()
    monkeypatch.setattr("sandbox.host_config._service.REGISTRY", built)
    return built


@pytest.fixture
def store(tmp_path, host_registry):
    return FactoryStateStore(tmp_path / "source")


@pytest.fixture
def target(tmp_path, host_registry):
    """A second host, as an import's destination."""
    return FactoryStateStore(tmp_path / "target")


def transfer(store) -> SettingsTransfer:
    return SettingsTransfer(store, HostConfig(store))


@pytest.fixture
def make_transfer():
    return transfer
