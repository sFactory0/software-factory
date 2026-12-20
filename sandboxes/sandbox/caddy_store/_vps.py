"""VPS SSH tar transport, Docker network probing, and local directory I/O for caddy-store."""

from __future__ import annotations

import io
from pathlib import Path
import subprocess
import tarfile

from sandbox.infra_deploy import VpsSshConfig, build_ssh_cmd

from ._github import is_declarative_caddy_relpath

DEFAULT_CADDY_DIR = "/opt/caddy"


def extract_tar_bytes_to_dict(tar_gz_bytes: bytes) -> dict[str, str]:
    """Decodes a gzipped tar archive into {rel_path: utf8_text} for declarative Caddy files."""
    if not tar_gz_bytes:
        return {}
    files: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(tar_gz_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            rel = member.name.lstrip("./")
            if not is_declarative_caddy_relpath(rel):
                continue
            extracted = tf.extractfile(member)
            if extracted is None:
                continue
            try:
                files[rel] = extracted.read().decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError(f"Non-UTF-8 file in /opt/caddy cannot be stored as plaintext: {rel}") from exc
    return dict(sorted(files.items()))


def fetch_vps_caddy_files(
    vps_config: VpsSshConfig,
    caddy_dir: str = DEFAULT_CADDY_DIR,
    timeout: int = 30,
) -> dict[str, str]:
    """Fetches declarative /opt/caddy/conf/ files and docker-compose.override.yml from VPS."""
    remote_script = (
        f"if [ ! -d '{caddy_dir}' ]; then exit 0; fi; "
        f"cd '{caddy_dir}' && {{ "
        f"[ -f docker-compose.override.yml ] && printf '%s\\n' 'docker-compose.override.yml'; "
        f"[ -d conf ] && find conf -type f ! -name '*.bak' ! -name '*.tmp' ! -name '*.swp' ! -name '*~' ! -name '.gitkeep' ! -name '.DS_Store' | sort; "
        f"}} | {{ list=$(cat); [ -n \"$list\" ] && printf '%s\\n' \"$list\" | tar -czf - -T -; }}"
    )
    res = subprocess.run(
        build_ssh_cmd(vps_config, remote_script),
        timeout=timeout,
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Failed reading {caddy_dir} from VPS: {err}")
    return extract_tar_bytes_to_dict(res.stdout)


def list_remote_docker_networks(vps_config: VpsSshConfig, timeout: int = 20) -> set[str]:
    """Returns the set of Docker network names currently existing on the target VPS."""
    res = subprocess.run(
        build_ssh_cmd(vps_config, "docker network ls --format '{{.Name}}'"),
        timeout=timeout,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Failed listing Docker networks on VPS: {res.stderr.strip()}")
    return {line.strip() for line in res.stdout.splitlines() if line.strip()}


def read_local_caddy_dir(local_dir: Path) -> dict[str, str]:
    """Reads declarative Caddy files from a local directory."""
    if not local_dir.is_dir():
        raise FileNotFoundError(f"Local Caddy directory not found: {local_dir}")
    files: dict[str, str] = {}
    for path in sorted(local_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(local_dir).as_posix()
        if is_declarative_caddy_relpath(rel):
            files[rel] = path.read_text(encoding="utf-8")
    return files


def write_local_caddy_dir(local_dir: Path, files: dict[str, str]) -> None:
    """Mirrors declarative Caddy files into a local directory for inspection."""
    local_dir.mkdir(parents=True, exist_ok=True)
    for rel, content in sorted(files.items()):
        if not is_declarative_caddy_relpath(rel):
            continue
        dest = (local_dir / rel).resolve()
        if local_dir.resolve() not in dest.parents:
            raise ValueError(f"Unsafe relative path: {rel}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
