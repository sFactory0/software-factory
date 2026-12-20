"""Every Compose file in the repository parses strictly, and the dashboard stack keeps its health checks.

Docker Compose rejects a mapping that repeats a key, but a lenient YAML load keeps the last one, so a
duplicated `healthcheck` slipped into `dashboard/docker-compose.prod.yml` and broke the deploy (issue #347).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SKIPPED_DIRS = {"node_modules", ".git", ".venv", ".next"}
PATTERNS = ("docker-compose*.yml", "docker-compose*.yaml", "compose.yml", "compose.yaml")


class _StrictLoader(yaml.SafeLoader):
    """A safe loader that raises on a repeated key instead of keeping the last value."""


def _construct_unique_mapping(loader: _StrictLoader, node: yaml.MappingNode, deep: bool = False):
    seen: set = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise ValueError(f"duplicate key {key!r} at line {key_node.start_mark.line + 1}")
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping)


def _load_strict(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_StrictLoader)


def _compose_files() -> list[Path]:
    found = {
        path
        for pattern in PATTERNS
        for path in ROOT.rglob(pattern)
        if not SKIPPED_DIRS.intersection(path.relative_to(ROOT).parts)
    }
    return sorted(found)


def test_the_strict_loader_rejects_a_repeated_key():
    with pytest.raises(ValueError, match="duplicate key 'healthcheck'"):
        yaml.load("web:\n  healthcheck: {}\n  healthcheck: {}\n", Loader=_StrictLoader)


def test_compose_files_are_found():
    names = {path.name for path in _compose_files()}
    assert {"docker-compose.prod.yml", "docker-compose.build.yml"} <= names


@pytest.mark.parametrize("path", _compose_files(), ids=lambda path: str(path.relative_to(ROOT)))
def test_compose_file_has_no_repeated_keys(path: Path):
    assert isinstance(_load_strict(path), dict)


def test_dashboard_stack_services_keep_their_own_health_checks():
    services = _load_strict(ROOT / "dashboard/docker-compose.prod.yml")["services"]

    assert "web" not in services
    assert services["factory-backend"]["healthcheck"]["test"][-1] == "http://127.0.0.1:8000/health"
    worker_check = " ".join(services["automation-worker"]["healthcheck"]["test"])
    assert "automation-worker.heartbeat" in worker_check
    # Staging and Installed Local Factory keep the dashboard web image and container.
    staging = _load_strict(ROOT / "dashboard/docker-compose.staging.yml")["services"]
    assert staging["factory-staging-web"]["healthcheck"]["test"][-1] == "http://127.0.0.1:3000/api/health"
    local = _load_strict(ROOT / "installer/docker-compose.local.yml")["services"]
    assert local["web"]["healthcheck"]["test"][-1] == "http://127.0.0.1:3000/api/health"


def test_host_dashboard_fallback_compose_and_deploy_paths_are_retired():
    assert not (ROOT / "dashboard-deployer/docker-compose.prod.yml").exists()
    assert not (ROOT / "dashboard-deployer/docker-compose.build.yml").exists()
    assert not (ROOT / "dashboard-deployer/deploy.sh").exists()
    prod = _load_strict(ROOT / "dashboard/docker-compose.prod.yml")["services"]
    assert "web" not in prod
    build = _load_strict(ROOT / "dashboard/docker-compose.build.yml")["services"]
    assert "web" not in build


def test_resource_plane_storage_keeps_raw_apis_off_the_hosted_app_network():
    compose = _load_strict(ROOT / "resource-plane/docker-compose.prod.yml")
    services = compose["services"]

    assert "ports" not in services["seaweedfs"]
    assert services["seaweedfs"]["networks"] == ["storage-network"]
    assert compose["networks"]["storage-network"]["internal"] is True

    proxy = services["s3-proxy"]
    assert proxy["ports"] == ["${HOST_BIND_IP:-0.0.0.0}:${S3_PORT:-8333}:8333"]
    assert set(proxy["networks"]) == {"dbhost-network", "storage-network"}
    assert "resources-seaweedfs" in proxy["networks"]["dbhost-network"]["aliases"]
    assert set(services["web"]["networks"]) == {"dbhost-network", "storage-network"}


def test_staging_stack_uses_unique_service_names_and_a_private_network():
    staging = _load_strict(ROOT / "dashboard/docker-compose.staging.yml")
    services = staging["services"]

    # Docker adds service names as network aliases; reusing factory-backend would shadow the Live Factory.
    assert set(services) == {
        "factory-staging-backend",
        "factory-staging-automation-worker",
        "factory-staging-testing-worker",
        "factory-staging-web",
    }
    assert "factory-backend" not in services
    assert "sandbox-dashboard-web" not in services
    assert staging["networks"]["private"]["name"] == "factory-staging-private"
    assert staging["networks"]["dbhost-network"]["external"] is True
    assert "factory-staging-web" in services["factory-staging-web"]["container_name"]
    assert "factory-staging-backend" in services["factory-staging-backend"]["container_name"]
    assert "factory-staging-automation-worker" in services["factory-staging-automation-worker"]["container_name"]
    assert "factory-staging-testing-worker" in services["factory-staging-testing-worker"]["container_name"]
    assert services["factory-staging-web"]["networks"] == ["dbhost-network", "private"]
    assert services["factory-staging-backend"]["networks"] == ["dbhost-network", "private"]
    assert services["factory-staging-automation-worker"]["networks"] == ["private"]
    assert services["factory-staging-testing-worker"]["networks"] == ["private"]
    # The runner image's build revision is authoritative; do not overwrite it with an unused unset variable.
    assert services["factory-staging-testing-worker"]["environment"]["FACTORY_REVISION"] == "${SOFTWARE_FACTORY_COMMIT:-unknown}"


def test_docs_worker_mounts_only_its_worker_the_shared_factory_state_for_vercel_credentials():
    backend = _load_strict(ROOT / "deployment-backend/compose.yml")
    services = backend["services"]
    docs = services["docs-worker"]

    assert "FACTORY_STATE_DB_PATH" in docs["environment"]
    assert docs["environment"]["FACTORY_STATE_DB_PATH"] == "/factory-state/factory.db"
    assert "../sandbox-dashboard/.data:/factory-state" in docs["volumes"]
    for name in ("dashboard-worker", "resources-worker", "staging-worker"):
        assert all("sandbox-dashboard" not in volume for volume in services[name]["volumes"])
        assert "FACTORY_STATE_DB_PATH" not in services[name]["environment"]


def test_production_stack_keeps_internal_traffic_on_its_own_private_network():
    prod = _load_strict(ROOT / "dashboard/docker-compose.prod.yml")
    services = prod["services"]

    assert prod["networks"]["private"]["name"] == "${DASHBOARD_COMPOSE_PROJECT:-sandbox-dashboard}-private"
    assert services["automation-worker"]["networks"] == ["private"]
    assert services["testing-worker"]["networks"] == ["private"]
    assert services["testing-worker"]["environment"]["FACTORY_REVISION"] == "${SOFTWARE_FACTORY_COMMIT:-unknown}"
    assert "private" in services["factory-backend"]["networks"]
    assert "web" not in services
