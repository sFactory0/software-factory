"""SSH configuration primitives and deploy-env helpers shared by infra_deploy."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import tempfile
from typing import Callable

from sandbox.config import parse_env_file
from sandbox import host_key
from sandbox.provenance import resolve_host_software_factory_provenance

DEFAULT_REMOTE_DIR = "/opt/resource-plane"
DEFAULT_SSH_PORT = 22
DEFAULT_SSH_USER = "root"


@dataclass
class VpsSshConfig:
    """Configuration required to connect and deploy to a target VPS."""

    host: str
    key_path: Path
    user: str = DEFAULT_SSH_USER
    port: int = DEFAULT_SSH_PORT
    remote_dir: str = DEFAULT_REMOTE_DIR


def materialize_ssh_private_key(private_key: str) -> Path:
    """Writes inline SSH private key material to a stable 0600 temp file."""
    normalized = private_key.replace("\r\n", "\n").rstrip() + "\n"
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]
    key_path = Path(tempfile.gettempdir()) / f"software-factory-vps-{digest}"
    if not key_path.is_file() or key_path.read_text(encoding="utf-8") != normalized:
        key_path.write_text(normalized, encoding="utf-8")
    key_path.chmod(0o600)
    return key_path


def build_ssh_cmd(
    config: VpsSshConfig,
    remote_cmd: str | None = None,
    *,
    known_hosts: Path | None = None,
    extra_options: tuple[str, ...] = (),
) -> list[str]:
    """Builds SSH commands, wrapping host deployment operations in remote flock.

    By default every command checks the Factory Host's key strictly against the pinned ``known_hosts`` (ADR 0143)
    and raises ``HostKeyError`` before any connection when nothing is pinned or the pin cannot be read. When
    ``FACTORY_DEPLOYMENT_HOST=1`` the command uses the pinned known_hosts file named by
    ``FACTORY_DEPLOYMENT_KNOWN_HOSTS_FILE``, and a caller that holds an explicit pin (the Dashboard connection
    probe) passes it as ``known_hosts``.
    """
    cmd = [
        "ssh",
        "-p",
        str(config.port),
        "-i",
        str(config.key_path),
    ]
    deployment_path = os.environ.get("FACTORY_DEPLOYMENT_KNOWN_HOSTS_FILE")
    if known_hosts is not None:
        selected_known_hosts = known_hosts
    elif os.environ.get("FACTORY_DEPLOYMENT_HOST") == "1":
        if not deployment_path or not Path(deployment_path).is_file():
            from sandbox.host_key._errors import HostKeyNotPinned
            raise HostKeyNotPinned(config.host, config.port, [])
        selected_known_hosts = Path(deployment_path)
    else:
        selected_known_hosts = host_key.ensure_known_hosts(config)
    cmd += [
        "-o", "StrictHostKeyChecking=yes",
        "-o", f"UserKnownHostsFile={host_key.ssh_option_value(selected_known_hosts)}",
        "-o", "GlobalKnownHostsFile=/dev/null",
    ]
    for option in extra_options:
        cmd += ["-o", option]
    cmd.append(f"{config.user}@{config.host}")
    if remote_cmd:
        lock_mode = os.environ.get("FACTORY_DEPLOYMENT_REMOTE_LOCK", "")
        if lock_mode:
            import shlex
            lock_path = os.environ.get(
                "FACTORY_DEPLOYMENT_REMOTE_LOCK_PATH", "/tmp/software-factory-deployment-vps.lock"
            )
            nonblocking = " -n" if lock_mode == "try" else ""
            remote_cmd = (
                f"flock -x{nonblocking} {shlex.quote(lock_path)} "
                f"sh -c {shlex.quote(remote_cmd)}"
            )
        cmd.append(remote_cmd)
    return cmd


def resolve_resources_commit(factory_root: Path) -> str | None:
    """Returns short commit label with dirty marker if local working tree is dirty."""
    prov = resolve_host_software_factory_provenance(factory_root)
    short = prov.get("SOFTWARE_FACTORY_COMMIT_SHORT", "").strip()
    commit = prov.get("SOFTWARE_FACTORY_COMMIT", "").strip()
    if not short or short == "unknown":
        return None
    if prov.get("SOFTWARE_FACTORY_DIRTY") == "1":
        return f"{short}*"
    return commit if commit and commit != "unknown" else short


def prepare_resource_plane_deploy_env(
    factory_root: Path,
    base_creds: dict[str, str],
    *,
    local_build: bool = False,
    commit: str | None = None,
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
    enforce_pinned: bool | None = None,
) -> dict[str, str]:
    """Populates commit, GHCR image ref, and transient registry credentials for Resource Plane deploy."""
    from sandbox.deployments._ghcr import ghcr_registry_env, resolve_or_build_stack_images

    deploy_env = dict(base_creds)
    resources_commit = (commit.strip() if commit and commit.strip() else None) or resolve_resources_commit(
        factory_root
    )
    if resources_commit:
        deploy_env["NEXT_PUBLIC_RESOURCES_COMMIT"] = resources_commit

    dotenv_map = parse_env_file(factory_root / ".env") if (factory_root / ".env").is_file() else {}
    env_map = {**dotenv_map, **os.environ}
    from sandbox.release_channel import official_release_mode, release_channel, resolve_release_for_deployment

    if not local_build and official_release_mode(env_map):
        channel = release_channel(env_map)
        requested = commit.strip() if commit and len(commit.strip()) == 40 else None
        release = resolve_release_for_deployment(env_map, commit=requested, channel=channel)
        deploy_env.update({
            "RESOURCES_WEB_IMAGE": release.manifest.images["resources-web"].reference,
            "NEXT_PUBLIC_RESOURCES_COMMIT": release.manifest.commit,
            "FACTORY_DEPLOYMENT_CHANNEL": "official-release",
            "FACTORY_RELEASE_MANIFEST_URL": getattr(release, "manifest_url", ""),
        })
        return deploy_env
    if not local_build:
        prov_full = (
            resolve_host_software_factory_provenance(factory_root)
            .get("SOFTWARE_FACTORY_COMMIT", "")
            .strip()
        )
        dirty = bool(resources_commit and resources_commit.endswith("*"))
        explicit_sha = commit.strip() if commit and len(commit.strip()) == 40 else None
        clean_sha = explicit_sha or (
            None
            if dirty
            else (prov_full if len(prov_full) == 40 else (resources_commit if resources_commit and len(resources_commit) == 40 else None))
        )
        deploy_env.update(
            resolve_or_build_stack_images(
                "resource-plane",
                clean_sha,
                env=dotenv_map,
                ensure_images_fn=ensure_images_fn,
                fallback_commit=resources_commit,
                enforce_pinned=enforce_pinned,
            )
        )
        deploy_env.update(ghcr_registry_env(dotenv_map))
    return deploy_env


def prepare_resource_plane_source(factory_root: Path, env_map: dict[str, str], commit: str | None, local_build: bool):
    """Return (resource-plane source directory, temporary directory or None) for an official deploy."""
    from sandbox.release_channel import official_release_mode, release_channel, resolve_release_for_deployment

    if local_build or not official_release_mode(env_map):
        return None, None
    channel = release_channel(env_map)
    requested = commit.strip() if commit and len(commit.strip()) == 40 else None
    release = resolve_release_for_deployment(env_map, commit=requested, channel=channel)
    source_tmp = tempfile.TemporaryDirectory(prefix="factory-resource-plane-release-")
    extracted = Path(source_tmp.name) / "source"
    channel.fetch_source(release, extracted)
    return extracted / "resource-plane", source_tmp
