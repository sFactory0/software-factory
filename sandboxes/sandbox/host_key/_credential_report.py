"""Read-only inventory of declared Resource Plane credentials outside ``staging.env``."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any
from urllib.parse import urlsplit

from sandbox.config_store import CentralConfigStore
from sandbox.env_store import is_sops_supported_format, parse_env_text, resolve_age_key
from sandbox.staging_env import (
    STAGING_CREDENTIAL_KEYS,
    STAGING_ENV_NAME,
    is_resource_plane_credential,
    is_staging_env_name,
    read_staging_env,
)


def _builder_apps() -> list[dict[str, str]]:
    """Read existing Builder records via SQLite read-only mode; do not initialize missing state."""
    from sandbox.apps._sqlite import resolve_state_paths

    _, path = resolve_state_paths()
    if not path.is_file():
        return []
    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as connection:
            rows = connection.execute("SELECT data_json FROM apps").fetchall()
        result = []
        for (raw,) in rows:
            record = json.loads(raw)
            if isinstance(record, dict) and record.get("database_name"):
                result.append({
                    "app": str(record.get("title") or record.get("slug") or "(unnamed app)"),
                    "database": str(record["database_name"]),
                })
        return result
    except Exception as exc:  # noqa: BLE001 - state errors can include arbitrary stored data
        raise RuntimeError(f"Builder database records could not be inspected ({type(exc).__name__}).") from None


def _store_repositories(store: CentralConfigStore) -> dict[str, list[str]]:
    """Return file names grouped by repositories represented under env/<repo>/ in the tree."""
    repos: dict[str, set[str]] = {}
    try:
        tree = store.list_tree()
        for entry in tree:
            path = str(entry.get("path", ""))
            parts = path.split("/")
            if len(parts) == 3 and parts[0] == "env" and entry.get("type") == "blob":
                repos.setdefault(parts[1], set()).add(parts[2])
            elif len(parts) > 3 and parts[0] == "env" and entry.get("type") == "blob":
                # Any nested files are also mapped environment files; display only their relative file name.
                repos.setdefault(parts[1], set()).add("/".join(parts[2:]))
    except Exception as exc:  # noqa: BLE001 - store errors must not echo response data
        raise RuntimeError(f"Central Config Store could not be inspected ({type(exc).__name__}).") from None
    return {repo: sorted(files) for repo, files in sorted(repos.items())}


def _data_hosts(values: dict[str, str], configured_hosts: set[str]) -> set[str]:
    hosts = set(configured_hosts)
    for key in ("DATABASE_URL", "AWS_ENDPOINT_URL_S3"):
        try:
            host = urlsplit(values.get(key, "").strip()).hostname
        except ValueError:
            host = None
        if host:
            hosts.add(host.lower().rstrip("."))
    return hosts


def _decode_file(
    store: CentralConfigStore,
    repo: str,
    name: str,
    *,
    age_key: str | None,
    decrypt: Any = None,
) -> dict[str, str]:
    from sandbox.env_store import decrypt_sops_payload

    path = f"env/{repo}/{name}"
    try:
        stored = store.read(path)
        if stored is None:
            return {}
        text = stored.content.decode("utf-8")
        if decrypt is not None:
            text = decrypt(text)
        else:
            text = decrypt_sops_payload(text, age_private_key=resolve_age_key(age_key), target_filename=Path(name).name)
        return parse_env_text(text)
    except Exception as exc:  # noqa: BLE001 - decryptor errors may contain secret plaintext
        raise RuntimeError(f"{repo}/{name} could not be inspected ({type(exc).__name__}).") from None


def run_credential_locations(
    *,
    store: CentralConfigStore,
    decrypt: Any = None,
    apps: list[dict[str, str]] | None = None,
    age_key: str | None = None,
) -> int:
    """Print names only and return nonzero for found or unreadable prior state."""
    from sandbox.env_store_push._sync import _resource_plane_hosts

    app_rows = _builder_apps() if apps is None else apps
    findings: list[tuple[str, str, str]] = []
    repositories = _store_repositories(store)
    for repo, files in repositories.items():
        try:
            # This is the only staging.env read/decryption path used by the report.
            staging = read_staging_env(store, repo, age_key=age_key, decrypt=decrypt)
        except Exception as exc:  # noqa: BLE001 - reader messages are already safe but type is enough here
            raise RuntimeError(f"{repo}/{STAGING_ENV_NAME} could not be inspected ({type(exc).__name__}).") from None
        hosts = _data_hosts(staging.values, _resource_plane_hosts(staging.values))
        for name in files:
            if is_staging_env_name(name) or name == "env.map" or not is_sops_supported_format(name):
                continue
            values = _decode_file(store, repo, name, age_key=age_key, decrypt=decrypt)
            for key, value in values.items():
                if key in {credential.name for credential in STAGING_CREDENTIAL_KEYS} and is_resource_plane_credential(key, value, hosts):
                    findings.append((repo, name, key))

    print("Resource Plane credentials outside staging.env (names only):")
    for repo, name, key in findings:
        print(f"  {repo}  {name}  {key}")
    for row in app_rows:
        if row.get("database"):
            print(f"  Builder app {row.get('app', '(unnamed app)')}  database {row['database']}")
    if not findings and not app_rows:
        print("  None found.")
    print(f"{len(findings)} credential location(s), {len(app_rows)} Builder database(s) found.")
    return 1 if findings or app_rows else 0
