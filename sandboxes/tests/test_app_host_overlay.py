"""The portable `web` compose file and the Factory Host's Host Overlay (ADR 0144, decisions 1 and 2).

The merged results are computed by the real `docker compose config` (it needs the Compose plugin, not a daemon) so that
"Compose merges the same names" is a fact about Compose and not about a fake of it. Where the plugin is missing the
Compose-backed tests are skipped; CI's runners have it.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from sandbox.app_deploy._compose import HOST_NETWORK, HOST_OVERLAY, HOST_OVERLAY_NAME, PROJECT_COMPOSE_NAME, compose_command, install_overlay_script

pytestmark = pytest.mark.slow_sandbox


REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "app-template" / "packages" / "web"
DB = REPO / "app-template" / "packages" / "db"
PORTABLE = WEB / "payload" / "docker-compose.yml"
LOCAL_DB = DB / "payload" / "docker-compose.db.yml"
# The `web` 1.0.0 compose file, byte for byte: the network, the mount and the CA path were inline.
WEB_1_0_0 = Path(__file__).parent / "fixtures" / "web-1.0.0-docker-compose.yml"
HOST_ENV = "APP_CONTAINER_NAME=my-app-web\nNEXT_PUBLIC_APP_URL=https://my-app.apps.example.test\nEXPO_PUBLIC_API_URL=https://my-app.apps.example.test\nDATABASE_URL=postgres://u:p@db.invalid:5432/app\n"


class _TolerantLoader(yaml.SafeLoader):
    """Reads the overlay's Compose-only `!reset` tag as plain data."""


_TolerantLoader.add_multi_constructor("!", lambda loader, suffix, node: loader.construct_sequence(node) if isinstance(node, yaml.SequenceNode) else None)


def _compose_available() -> bool:
    docker = shutil.which("docker")
    if not docker:
        return False
    return subprocess.run([docker, "compose", "version"], capture_output=True, check=False).returncode == 0


needs_compose = pytest.mark.skipif(not _compose_available(), reason="the docker compose plugin is not installed")


def merged(directory: Path, *files: str, env: str = HOST_ENV) -> dict:
    """`docker compose -p my-app -f ... config --format json` in `directory`, with every profile on."""
    (directory / ".env").write_text(env, encoding="utf-8")
    command = ["docker", "compose", "-p", "my-app"]
    for name in files:
        command += ["-f", name]
    result = subprocess.run(
        [*command, "--profile", "migrate", "config", "--format", "json"],
        cwd=directory, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.fixture
def project(tmp_path):
    """A project directory the way `deploy-app` leaves it on the host: the project's compose file and the overlay beside it."""
    shutil.copy(PORTABLE, tmp_path / PROJECT_COMPOSE_NAME)
    (tmp_path / HOST_OVERLAY_NAME).write_text(HOST_OVERLAY, encoding="utf-8")
    shutil.copy(WEB_1_0_0, tmp_path / "docker-compose.1.0.0.yml")
    shutil.copy(LOCAL_DB, tmp_path / "docker-compose.db.yml")
    return tmp_path


# --- the portable file ----------------------------------------------------------------------------------------------


def test_the_portable_file_names_nothing_that_only_the_factory_host_has():
    text = PORTABLE.read_text(encoding="utf-8")
    body = yaml.safe_load(text)
    assert set(body) == {"services"}, "no top-level networks or volumes"
    assert set(body["services"]) == {"web", "migrate"}
    for service in body["services"].values():
        assert not {"networks", "volumes", "container_name"} & set(service)
        assert "RESOURCE_PLANE_CA_CERT" not in (service.get("environment") or {})
    for host_only in ("dbhost-network", ".certs", "RESOURCE_PLANE_CA_CERT", "container_name", "APP_CONTAINER_NAME"):
        assert host_only not in body["services"].__repr__()
    # The health check and migrate command stay; environment-specific public URLs are runtime-only now.
    web, migrate = body["services"]["web"], body["services"]["migrate"]
    assert "ports" not in migrate and web["ports"] == ["127.0.0.1:${WEB_PORT:-3000}:3000"], "loopback only, never 0.0.0.0"
    assert web["healthcheck"]["test"][-1] == "http://127.0.0.1:3000/api/health"
    assert "args" not in web["build"]
    assert web["env_file"] == [".env"], "runtime configuration still comes from the project's environment file"
    assert migrate["command"] == ["node", "scripts/migrate.mjs"] and migrate["profiles"] == ["migrate"]
    assert migrate["working_dir"] == "/app/apps/web" and migrate["build"]["target"] == "runner"


def test_the_header_documents_the_one_line_run_with_the_local_database_and_its_database_url():
    header = PORTABLE.read_text(encoding="utf-8").split("services:", 1)[0]
    assert "docker compose -f docker-compose.yml -f docker-compose.db.yml up -d --build --wait" in header
    assert "DATABASE_URL=postgres://postgres:postgres@database:5432/app" in header
    # The service name the header tells the container to use is the one the database payload defines.
    assert list(yaml.safe_load(LOCAL_DB.read_text(encoding="utf-8"))["services"]) == ["database"]


def test_the_overlay_is_the_factorys_own_and_not_in_the_web_payload():
    registry = json.loads((REPO / "app-template" / "features.json").read_text(encoding="utf-8"))["features"]
    assert HOST_OVERLAY_NAME not in registry["web"]["payload"]
    assert not (WEB / "payload" / HOST_OVERLAY_NAME).exists()
    assert not list((REPO / "app-template").rglob(HOST_OVERLAY_NAME)), "no project and no template carries the overlay"
    # It holds no secret: its variables name the selected image and container, and the certificate path is not a credential.
    assert [token for token in re.findall(r"\$\{(\w+)", HOST_OVERLAY)] == ["APP_IMAGE", "APP_CONTAINER_NAME", "APP_CONTAINER_NAME", "APP_IMAGE", "APP_CONTAINER_NAME"]
    parsed = yaml.load(HOST_OVERLAY, Loader=_TolerantLoader)
    assert not re.search(r"(PASSWORD|SECRET|TOKEN|KEY)\w*\s*:", yaml.dump(parsed), flags=re.IGNORECASE)
    assert "ports: !reset []" in HOST_OVERLAY, "the overlay removes the portable file's published port on the Factory Host"


@needs_compose
def test_the_portable_file_alone_resolves_without_the_hosts_network_mount_or_certificate(project):
    config = merged(project, PROJECT_COMPOSE_NAME)
    assert set(config["services"]) == {"web", "migrate"}
    assert set(config["networks"]) == {"default"}, "no external network"
    for name, service in config["services"].items():
        assert "volumes" not in service, f"{name} mounts nothing"
        assert "RESOURCE_PLANE_CA_CERT" not in service["environment"]
        assert service["networks"] == {"default": None}
    assert "container_name" not in config["services"]["web"]
    assert "args" not in config["services"]["web"]["build"], "the image build is independent of the project hostname"
    assert config["services"]["web"]["environment"]["NEXT_PUBLIC_APP_URL"] == "https://my-app.apps.example.test"
    assert config["services"]["web"]["environment"]["EXPO_PUBLIC_API_URL"] == "https://my-app.apps.example.test"


@needs_compose
def test_the_portable_file_alone_publishes_the_web_port_on_loopback_and_web_port_changes_it(project):
    (published,) = merged(project, PROJECT_COMPOSE_NAME)["services"]["web"]["ports"]
    assert (published["host_ip"], published["published"], published["target"]) == ("127.0.0.1", "3000", 3000)
    (moved,) = merged(project, PROJECT_COMPOSE_NAME, env=HOST_ENV + "WEB_PORT=8080\n")["services"]["web"]["ports"]
    assert (moved["host_ip"], moved["published"], moved["target"]) == ("127.0.0.1", "8080", 3000)
    assert "ports" not in merged(project, PROJECT_COMPOSE_NAME)["services"]["migrate"]


@needs_compose
def test_the_overlay_removes_the_published_port_on_the_factory_host_whatever_web_port_says(project):
    for env in (HOST_ENV, HOST_ENV + "WEB_PORT=8080\n"):
        config = merged(project, PROJECT_COMPOSE_NAME, HOST_OVERLAY_NAME, env=env)
        assert "ports" not in config["services"]["web"] and "ports" not in config["services"]["migrate"]
    # No resolved config of a 1.0.0 project publishes a port either, with or without the overlay.
    for files in (("docker-compose.1.0.0.yml",), ("docker-compose.1.0.0.yml", HOST_OVERLAY_NAME)):
        assert all("ports" not in service for service in merged(project, *files)["services"].values())


@needs_compose
def test_the_portable_file_and_the_local_database_file_share_one_network_and_the_database_is_named_database(project):
    config = merged(project, PROJECT_COMPOSE_NAME, "docker-compose.db.yml")
    assert set(config["services"]) == {"web", "migrate", "database"}
    assert set(config["networks"]) == {"default"}
    for service in config["services"].values():
        assert service["networks"] == {"default": None}, "every service is on the project's default network, so `database` resolves"
    assert config["services"]["database"]["environment"]["POSTGRES_DB"] == "app"


# --- the overlay and the 1.0.0 file ------------------------------------------------------------------------------------


@needs_compose
def test_the_overlay_adds_the_host_network_mount_certificate_path_and_container_name(project):
    config = merged(project, PROJECT_COMPOSE_NAME, HOST_OVERLAY_NAME)
    assert set(config["networks"]) == {HOST_NETWORK}
    assert (config["networks"][HOST_NETWORK]["name"], config["networks"][HOST_NETWORK]["external"]) == (HOST_NETWORK, True)
    web, migrate = config["services"]["web"], config["services"]["migrate"]
    assert web["container_name"] == "my-app-web"
    for service in (web, migrate):
        assert service["environment"]["RESOURCE_PLANE_CA_CERT"] == "/app/.certs/ca.crt"
        assert service["networks"] == {HOST_NETWORK: None}
        (mount,) = service["volumes"]
        assert (mount["target"], mount["read_only"], mount["source"]) == ("/app/.certs", True, str(project / ".certs"))
    assert web["environment"]["NODE_ENV"] == "production" and web["environment"]["DATABASE_URL"].startswith("postgres://")


@needs_compose
def test_a_project_on_the_1_0_0_compose_file_resolves_the_same_with_the_overlay_as_without(project):
    alone = merged(project, "docker-compose.1.0.0.yml")
    with_overlay = merged(project, "docker-compose.1.0.0.yml", HOST_OVERLAY_NAME)
    for service in ("web", "migrate"):
        alone["services"][service]["image"] = "my-app-web:local"
    assert with_overlay == alone
    assert set(alone["networks"]) == {HOST_NETWORK} and alone["networks"][HOST_NETWORK]["external"] is True
    assert alone["services"]["web"]["container_name"] == "my-app-web"


@needs_compose
def test_the_portable_file_with_the_overlay_has_the_runtime_shape_the_1_0_0_file_had(project):
    old = merged(project, "docker-compose.1.0.0.yml")
    new = merged(project, PROJECT_COMPOSE_NAME, HOST_OVERLAY_NAME)
    # 1.2.0 removes the public URL build args; deploy-app continues to set those values in .env at runtime.
    old["services"]["web"]["build"].pop("args")
    old["services"]["migrate"]["build"]["target"] = "runner"
    old["services"]["migrate"]["command"] = ["node", "scripts/migrate.mjs"]
    old["services"]["migrate"]["working_dir"] = "/app/apps/web"
    for service in ("web", "migrate"):
        old["services"][service]["image"] = "my-app-web:local"
    assert new == old
    # The two files differ only in where the host's parts are declared, so the shapes are compared service by service too.
    for name in ("web", "migrate"):
        assert new["services"][name] == old["services"][name]


@needs_compose
def test_the_fallback_image_tag_differs_per_app_so_host_builds_never_share_a_tag(project):
    """Without APP_IMAGE (a --build-on-host deploy) two apps must not build into one image name."""
    first = merged(project, PROJECT_COMPOSE_NAME, HOST_OVERLAY_NAME, env="APP_CONTAINER_NAME=first-web\n")
    second = merged(project, PROJECT_COMPOSE_NAME, HOST_OVERLAY_NAME, env="APP_CONTAINER_NAME=second-web\n")
    assert first["services"]["web"]["image"] == "first-web:local"
    assert second["services"]["web"]["image"] == "second-web:local"
    pinned = merged(project, PROJECT_COMPOSE_NAME, HOST_OVERLAY_NAME, env="APP_CONTAINER_NAME=first-web\nAPP_IMAGE=ghcr.io/o/r:abc\n")
    assert {pinned["services"]["web"]["image"], pinned["services"]["migrate"]["image"]} == {"ghcr.io/o/r:abc"}


@needs_compose
def test_the_overlay_does_not_depend_on_the_environment_it_is_resolved_in(project):
    # Without APP_CONTAINER_NAME the old file named the container `app-web`; the overlay keeps that default.
    bare = "NEXT_PUBLIC_APP_URL=https://my-app.apps.example.test\n"
    old = merged(project, "docker-compose.1.0.0.yml", env=bare)
    old["services"]["web"]["build"].pop("args")
    old["services"]["migrate"]["build"]["target"] = "runner"
    old["services"]["migrate"]["command"] = ["node", "scripts/migrate.mjs"]
    old["services"]["migrate"]["working_dir"] = "/app/apps/web"
    for service in ("web", "migrate"):
        old["services"][service]["image"] = "app-web:local"
    assert merged(project, PROJECT_COMPOSE_NAME, HOST_OVERLAY_NAME, env=bare) == old
    assert merged(project, PROJECT_COMPOSE_NAME, HOST_OVERLAY_NAME, env=bare)["services"]["web"]["container_name"] == "app-web"


# --- the commands -----------------------------------------------------------------------------------------------------


def test_every_compose_command_names_the_project_file_and_the_overlay_in_the_project_directory():
    for args in (["build"], ["--profile", "migrate", "run", "--rm", "migrate"], ["up", "-d", "--remove-orphans"], ["logs", "--tail=40"], ["down"]):
        command = compose_command("/root/my-app", "my-app", *args)
        assert command.startswith("cd /root/my-app && docker compose -p my-app -f docker-compose.yml -f docker-compose.factory-host.yml ")
        assert command.endswith(" ".join(args))
    assert compose_command("/root/my app", "my-app", "build").startswith("cd '/root/my app' && ")


def test_the_install_script_writes_exactly_the_overlay_beside_the_project_files(tmp_path):
    (tmp_path / "stale").mkdir()
    subprocess.run(["bash", "-c", install_overlay_script(str(tmp_path))], check=True)
    written = tmp_path / HOST_OVERLAY_NAME
    assert written.read_text(encoding="utf-8") == HOST_OVERLAY
    assert written.stat().st_mode & 0o777 == 0o644
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(["stale", HOST_OVERLAY_NAME]), "no temporary file is left"
    subprocess.run(["bash", "-c", install_overlay_script(str(tmp_path))], check=True)
    assert written.read_text(encoding="utf-8") == HOST_OVERLAY
