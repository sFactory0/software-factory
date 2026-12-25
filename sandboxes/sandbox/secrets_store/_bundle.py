"""Turns a Secrets Store bundle into the launch bundle the sandboxes already consume (ADR 0241).

The Store keeps each record by kind. A sandbox receives the shape it has always received: the env.map
text, the list of (source, destination) mappings, and the decrypted content of each mapped file. Staging
Credentials are never part of a sandbox bundle (ADR 0136), so a staging.env mapping is dropped here.
"""

from __future__ import annotations

from typing import Any

from sandbox.env_map import env_map_without_staging, parse_env_map
from sandbox.staging_env import is_staging_env_name

DEFAULT_MAP = "default.env=.env\n"


def kind_for_name(name: str) -> str:
    """The record kind of a file name: the env map, an env file, or a mapped file (as the importer names them)."""
    if name == "env.map":
        return "map"
    if name.endswith(".env"):
        return "env"
    return "file"


def is_empty(store_bundle: dict[str, Any]) -> bool:
    return not any(store_bundle.get(kind) for kind in ("env", "map", "file"))


def launch_files(store_bundle: dict[str, Any]) -> dict[str, Any] | None:
    """The env map, mappings and mapped file contents; None when the repository holds no env files."""
    env = store_bundle.get("env") or {}
    mapped = store_bundle.get("file") or {}
    maps = store_bundle.get("map") or {}
    if not env and not mapped and not maps:
        return None
    raw_map = maps.get("env.map")
    if raw_map is None:
        if "default.env" not in env:
            return None
        raw_map = DEFAULT_MAP
    mappings = [(source, dest) for source, dest in parse_env_map(raw_map) if not is_staging_env_name(source)]
    files: dict[str, str] = {}
    for source, _destination in mappings:
        if source in env:
            files[source] = env[source]
        elif source in mapped:
            files[source] = mapped[source]
    return {
        "env_map_content": env_map_without_staging(raw_map),
        "mappings": mappings,
        "files": files,
    }


def git_identity(store_bundle: dict[str, Any]) -> dict[str, str] | None:
    from sandbox.secrets_store._envtext import parse

    text = (store_bundle.get("env") or {}).get("git.env")
    if text is None:
        return None
    return parse(text) or None
