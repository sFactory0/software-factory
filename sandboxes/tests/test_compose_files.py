"""Every Compose file in the repository parses strictly, and the dashboard stack keeps its health checks.

Docker Compose rejects a mapping that repeats a key, but a lenient YAML load keeps the last one, so a
duplicated `healthcheck` slipped into `dashboard/docker-compose.prod.yml` and broke the deploy (issue #347).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
STACK = ROOT / "dashboard/docker-compose.stack.yml"
BUILD = ROOT / "dashboard/docker-compose.build.yml"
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
    assert {"docker-compose.stack.yml", "docker-compose.build.yml"} <= names


@pytest.mark.parametrize("path", _compose_files(), ids=lambda path: str(path.relative_to(ROOT)))
def test_compose_file_has_no_repeated_keys(path: Path):
    assert isinstance(_load_strict(path), dict)


def test_dashboard_stack_services_keep_their_own_health_checks():
    services = _load_strict(STACK)["services"]

    assert services["factory-backend"]["healthcheck"]["test"][-1] == "http://127.0.0.1:8000/health"
    assert services["factory-staging-web"]["healthcheck"]["test"][-1] == "http://127.0.0.1:3000/api/health"
    assert "automation-worker" not in services
    assert "testing-worker" not in services
    local = _load_strict(ROOT / "installer/docker-compose.local.yml")["services"]
    assert "automation-worker" not in local
    assert "testing-worker" not in local
    assert local["web"]["healthcheck"]["test"][-1] == "http://127.0.0.1:3000/api/health"


def test_the_three_retired_stack_files_are_gone_and_one_stack_file_replaces_them():
    for name in ("docker-compose.prod.yml", "docker-compose.staging.yml", "docker-compose.staging.build.yml"):
        assert not (ROOT / "dashboard" / name).exists()
    assert STACK.is_file()
    assert BUILD.is_file()


def test_host_dashboard_fallback_compose_and_deploy_paths_are_retired():
    assert not (ROOT / "dashboard-deployer/docker-compose.prod.yml").exists()
    assert not (ROOT / "dashboard-deployer/docker-compose.build.yml").exists()
    assert not (ROOT / "dashboard-deployer/deploy.sh").exists()
    assert "web" not in _load_strict(STACK)["services"]
    assert "web" not in _load_strict(BUILD)["services"]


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


def test_each_stack_service_declares_its_profile_role_and_data_directory_explicitly():
    services = _load_strict(STACK)["services"]

    for name, service in services.items():
        (profile,) = service["profiles"]
        assert service["environment"]["FACTORY_INSTANCE_ROLE"] == profile, name
        if name.endswith("backend"):
            # The container sees /app/.data; the host side is the declared FACTORY_DATA_DIR, never a fixed path.
            assert service["environment"]["FACTORY_DATA_DIR"] == "/app/.data", name
            assert any(
                volume.startswith("${FACTORY_DATA_DIR:?") and volume.endswith(":/app/.data") for volume in service["volumes"]
            ), name


def test_the_two_stacks_never_share_a_service_key_and_the_live_key_is_unchanged():
    services = _load_strict(STACK)["services"]
    live = {name for name, service in services.items() if service["profiles"] == ["live"]}
    staging = {name for name, service in services.items() if service["profiles"] == ["staging"]}

    # Docker adds service names as network aliases on dbhost-network, so a shared key would shadow the other stack (ADR 0184).
    assert live == {"factory-backend"}
    assert staging == {"factory-staging-backend", "factory-staging-web"}
    assert live.isdisjoint(staging)


def test_the_build_overlay_builds_every_service_in_the_stack_file():
    services = _load_strict(STACK)["services"]
    build = _load_strict(BUILD)["services"]

    assert set(build) == set(services)
    assert all("build" in service for service in build.values())


def test_staging_stack_uses_unique_service_names_and_a_private_network():
    stack = _load_strict(STACK)
    services = stack["services"]

    assert "sandbox-dashboard-web" not in services
    # Staging's project is factory-staging, so its private network is factory-staging-private.
    private = stack["networks"]["private"]["name"]
    assert private.replace("${DASHBOARD_COMPOSE_PROJECT:-sandbox-dashboard}", "factory-staging") == "factory-staging-private"
    assert stack["networks"]["dbhost-network"]["external"] is True
    assert services["factory-staging-web"]["networks"] == ["dbhost-network", "private"]
    assert services["factory-staging-backend"]["networks"] == ["dbhost-network", "private"]
    assert "factory-staging-web" in services["factory-staging-web"]["container_name"]
    assert "factory-staging-backend" in services["factory-staging-backend"]["container_name"]


def test_docs_worker_mounts_only_its_worker_the_shared_factory_state_for_vercel_credentials():
    backend = _load_strict(ROOT / "deployment-backend/compose.yml")
    services = backend["services"]
    docs = services["docs-worker"]

    assert "FACTORY_STATE_DB_PATH" in docs["environment"]
    assert docs["environment"]["FACTORY_STATE_DB_PATH"] == "/factory-state/factory.db"
    # The docs worker reads the Production database from the explicit data directory, never a relative old path (issue #765).
    assert any(
        volume.startswith("${FACTORY_DATA_DIR:?") and volume.endswith(":/factory-state") for volume in docs["volumes"]
    )
    assert not any("sandbox-dashboard" in volume for volume in docs["volumes"])
    for name in ("dashboard-worker", "resources-worker", "staging-worker"):
        assert all("sandbox-dashboard" not in volume for volume in services[name]["volumes"])
        assert "FACTORY_STATE_DB_PATH" not in services[name]["environment"]
