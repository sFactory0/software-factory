"""Fakes and fixtures for host-service installer tests; no real SSH, systemd, or filesystem mutation."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
from types import SimpleNamespace

from sandbox.host_ingress import IngressResult
from sandbox.host_service._transport import HostServiceError

REPO_ROOT = Path(__file__).resolve().parents[3]
COMMIT_1 = "1" * 40
COMMIT_2 = "2" * 40
VERSION_1 = "v1.2.3"
VERSION_2 = "v1.3.0"
MANIFEST_URL = "https://example.com/latest.json"
SOURCE_URL = "https://example.com/source.tar.gz"


def manifest_payload(version: str, commit: str, source_sha: str) -> dict:
    images = {}
    for component in ("factory-backend", "t3-host", "resources-web"):
        images[component] = {
            "repository": f"ghcr.io/youngmahesh/software-factory-{component}",
            "tag": f"sha-{commit}",
            "digest": "sha256:" + "a" * 64,
        }
    for component in ("environment-default", "environment-modal"):
        images[component] = {
            "repository": "docker.io/youngmahesh/software-factory-environment",
            "tag": f"env-{component}",
            "digest": "sha256:" + "b" * 64,
        }
    return {
        "schema_version": 1,
        "channel": "official",
        "version": version,
        "release_tag": version,
        "commit": commit,
        "published_at": "2026-12-27T00:00:00Z",
        "source": {"url": SOURCE_URL, "sha256": source_sha, "filename": "source.tar.gz"},
        "images": images,
    }


def source_archive(
    extra: dict[str, bytes] | None = None,
    *,
    omit_lock: bool = False,
    omit_pyproject: bool = False,
) -> tuple[bytes, str]:
    files = {
        "README.md": b"factory\n",
        "sandboxes/__init__.py": b"",
    }
    if not omit_lock:
        files["requirements-host.lock"] = (REPO_ROOT / "requirements-host.lock").read_bytes()
    if not omit_pyproject:
        files["pyproject.toml"] = (REPO_ROOT / "pyproject.toml").read_bytes()
    if extra:
        files.update(extra)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, content in files.items():
            info = tarfile.TarInfo(f"software-factory/{name}")
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    data = buffer.getvalue()
    return data, hashlib.sha256(data).hexdigest()


class ReleaseFixture:
    def __init__(
        self,
        version: str = VERSION_1,
        commit: str = COMMIT_1,
        *,
        omit_lock: bool = False,
        omit_pyproject: bool = False,
        extra_files: dict[str, bytes] | None = None,
    ):
        self.version = version
        self.commit = commit
        self.archive, self.sha = source_archive(
            extra_files, omit_lock=omit_lock, omit_pyproject=omit_pyproject
        )
        self.payload = manifest_payload(version, commit, self.sha)
        self.requests: list[str] = []

    def set_manifest_sha(self, sha: str) -> None:
        self.payload["source"]["sha256"] = sha


def make_channel(tmp_path: Path, state: dict):
    from sandbox.release_channel import OfficialReleaseChannel

    request_log = state.setdefault("requests", [])

    def fetch(url: str, max_bytes: int = 0) -> bytes:
        request_log.append(url)
        if url == MANIFEST_URL:
            return json.dumps(state["manifest"]).encode()
        if url == state["manifest"]["source"]["url"]:
            return state["archive"]
        if url.endswith("releases.json"):
            return b"[]"
        raise OSError(f"unexpected URL {url}")

    return OfficialReleaseChannel(
        manifest_url=MANIFEST_URL,
        releases_url="https://example.com/releases.json",
        cache_dir=tmp_path / "cache",
        fetch_bytes=fetch,
        image_digest_checker=lambda _image: True,
    )


class FakeHost:
    """In-memory stand-in for SshHost; every mutation is recorded."""

    def __init__(self, *, layout):
        self.layout = layout
        self.files: dict[str, str] = {}
        self.modes: dict[str, str] = {}
        self.dirs: set[str] = set()
        self.directories: set[str] = {
            layout.data_dir("live"), layout.data_dir("staging"),
        }
        self.uploads: dict[str, list[str]] = {}
        self.current: dict[str, str] = {}
        self.calls: list[tuple] = []
        self.verify_calls: list[tuple[str, str, str | None]] = []
        self.origin_calls: list[tuple[str, str]] = []
        self.containers: dict[str, dict] = {}
        self.old_commits = {
            "factory-backend": "8" * 40,
            "factory-staging-backend": "7" * 40,
        }
        self.active_services: set[str] = set()
        self.fail_verify_commits: set[str] = set()
        self.fail_origins: dict[str, int] = {}
        self.fail_environment = False
        self.fail_restart = False
        self.fail_stop_service = False
        self.fail_stop_container = False
        self.fail_start_container = False
        self.fail_route_apply_calls = 0

    def read_file(self, path: str) -> str | None:
        self.calls.append(("read", path))
        return self.files.get(path)

    def write_file(self, path: str, content: str | bytes, mode: str = "0600") -> None:
        self.calls.append(("write", path, mode))
        self.files[path] = content.decode() if isinstance(content, bytes) else content
        self.modes[path] = mode

    def upload_directory(self, source: Path, destination: str) -> None:
        self.calls.append(("upload", destination, str(source)))
        if destination in self.dirs or destination in self.files:
            raise HostServiceError(f"destination exists: {destination}")
        self.dirs.add(destination)
        self.uploads[destination] = sorted(
            str(path.relative_to(source)) for path in Path(source).rglob("*")
        )

    def remove_tree(self, path: str) -> None:
        self.calls.append(("remove", path))
        self.files.pop(path, None)
        self.modes.pop(path, None)
        self.dirs.discard(path)
        self.directories.discard(path)
        self.uploads.pop(path, None)
        for name in list(self.files):
            if name.startswith(path.rstrip("/") + "/"):
                self.files.pop(name, None)
        if path.endswith("/current"):
            self.current.pop(path.rsplit("/", 1)[0], None)

    def remove_file(self, path: str) -> None:
        self.calls.append(("remove", path))
        self.files.pop(path, None)
        self.modes.pop(path, None)

    def directory_exists(self, path: str) -> bool:
        self.calls.append(("directory_exists", path))
        return path in self.dirs or path in self.directories

    def container_exists(self, container_name: str) -> bool:
        self.calls.append(("container_exists", container_name))
        return container_name in self.containers

    def container_running(self, container_name: str) -> bool:
        self.calls.append(("container_running", container_name))
        return bool(self.containers.get(container_name, {}).get("running"))

    def stop_container(self, container_name: str) -> None:
        self.calls.append(("container_stop", container_name))
        if self.fail_stop_container:
            raise HostServiceError(f"docker stop failed: {container_name}")
        if container_name not in self.containers:
            raise HostServiceError(f"container missing: {container_name}")
        self.containers[container_name]["running"] = False

    def start_container(self, container_name: str) -> None:
        self.calls.append(("container_start", container_name))
        if self.fail_start_container:
            raise HostServiceError(f"docker start failed: {container_name}")
        if container_name not in self.containers:
            raise HostServiceError(f"container missing: {container_name}")
        self.containers[container_name]["running"] = True

    def service_active(self, unit_name: str) -> bool:
        self.calls.append(("service_active", unit_name))
        return unit_name in self.active_services

    def install_environment(self, release_dir: str) -> None:
        self.calls.append(("install_environment", release_dir))
        if self.fail_environment:
            raise HostServiceError("pip install failed")
        if release_dir not in self.dirs:
            raise HostServiceError(f"release directory missing: {release_dir}")
        if f"{release_dir}/.env" not in self.files or f"{release_dir}/factory-backend.service" not in self.files:
            raise HostServiceError("release env/unit was not written before environment install")

    def activate_release(self, role_dir: str, release_name: str) -> None:
        self.calls.append(("activate", role_dir, release_name))
        if f"{role_dir}/releases/{release_name}" not in self.dirs:
            raise HostServiceError(f"release missing: {release_name}")
        self.current[role_dir] = release_name

    def daemon_reload(self) -> None:
        self.calls.append(("daemon_reload",))

    def enable_service(self, unit_name: str) -> None:
        self.calls.append(("enable", unit_name))

    def restart_service(self, unit_name: str) -> None:
        self.calls.append(("restart", unit_name))
        if self.fail_restart:
            raise HostServiceError("systemctl restart failed")
        self.active_services.add(unit_name)

    def stop_service(self, unit_name: str) -> None:
        self.calls.append(("stop", unit_name))
        if self.fail_stop_service:
            raise HostServiceError("systemctl stop failed")
        self.active_services.discard(unit_name)

    def apply_ingress_configuration(
        self,
        files: dict[str, str],
        *,
        route=None,
        caddy_dir: str = "/opt/caddy",
        container_name: str = "caddy",
        network: str = "dbhost-network",
        timeout: int = 360,
    ):
        self.calls.append(("route_apply", tuple(sorted(files)), route, caddy_dir))
        if not self.container_running(container_name):
            return IngressResult(False, False, "Caddy is not running.")
        if self.fail_route_apply_calls > 0:
            self.fail_route_apply_calls -= 1
            return IngressResult(False, False, "simulated route reload failure")
        for relative, content in files.items():
            self.files[f"{caddy_dir}/{relative}"] = content
        return IngressResult(True, True, "Host Ingress Proxy updated and activated.")

    def verify_backend(self, bind: str, env_file: str) -> dict:
        self.calls.append(("verify_backend", bind, env_file))
        path = Path(env_file)
        role_dir = str(path.parent.parent.parent)
        current = self.current.get(role_dir)
        self.verify_calls.append((bind, env_file, current))
        if current != path.parent.name:
            raise HostServiceError("active release pointer does not match verified env file")
        text = self.files.get(env_file, "")
        env = {}
        for line in text.splitlines():
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                env[key] = value.strip().strip('"')
        commit = env.get("SOFTWARE_FACTORY_COMMIT", "")
        if commit in self.fail_verify_commits:
            return {
                "health": {"status": "ok", "app": "factory-backend"},
                "version": {"commit": "0" * 40, "commit_short": "0000000"},
            }
        return {
            "health": {"status": "ok", "app": "factory-backend"},
            "version": {"commit": commit, "commit_short": commit[:7], "ref": env.get("SOFTWARE_FACTORY_REF")},
        }


    def _env_commit(self, env_file: str) -> str:
        text = self.files.get(env_file, "")
        for line in text.splitlines():
            if line.startswith("SOFTWARE_FACTORY_COMMIT="):
                return line.split("=", 1)[1].strip().strip('"')
        return ""

    def verify_origin(self, origin: str, env_file: str) -> dict:
        self.calls.append(("verify_origin", origin, env_file))
        self.origin_calls.append((origin, env_file))
        remaining = self.fail_origins.get(origin, 0)
        if remaining > 0:
            self.fail_origins[origin] = remaining - 1
            raise HostServiceError(f"simulated routed verification failure at {origin}")
        host = origin.split("://", 1)[-1].split("/", 1)[0]
        matcher = re.compile(r"\bhost\s+" + re.escape(host) + r"(?:\s|$)")
        matches = [
            content for path, content in self.files.items()
            if path.startswith("/opt/caddy/conf/") and matcher.search(content)
        ]
        if not matches:
            raise HostServiceError(f"no route matches {origin}")
        content = matches[0]
        if "172.24.0.1:" in content:
            role = "staging" if (host.startswith("staging.") or host.startswith("preview-api.")) else "live"
            unit = f"factory-backend-{role}.service"
            if unit not in self.active_services:
                raise HostServiceError(f"{unit} is not active")
            commit = self._env_commit(env_file)
            if not commit:
                raise HostServiceError(f"no release commit in {env_file}")
            return {
                "health": {"status": "ok", "app": "factory-backend"},
                "version": {"commit": commit, "commit_short": commit[:7]},
            }
        for container in ("factory-staging-backend", "factory-backend"):
            if f"{container}:8000" in content:
                if not self.container_running(container):
                    raise HostServiceError(f"{container} is not running")
                if env_file not in self.files:
                    raise HostServiceError(f"env file missing: {env_file}")
                commit = self.old_commits[container]
                return {
                    "health": {"status": "ok", "app": "factory-backend"},
                    "version": {"commit": commit, "commit_short": commit[:7]},
                }
        raise HostServiceError(f"route for {origin} has no known upstream")


def base_env() -> dict[str, str]:
    return {
        "APPS_BASE_DOMAIN": "apps.example.com",
        "WEB_UI_USERNAME": "operator",
        "WEB_UI_PASSWORD": "dashboard-secret",
        "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
    }


__all__ = [
    "COMMIT_1",
    "COMMIT_2",
    "FakeHost",
    "MANIFEST_URL",
    "VERSION_1",
    "VERSION_2",
    "ReleaseFixture",
    "base_env",
    "make_channel",
    "manifest_payload",
    "source_archive",
]
