"""Host-owned repository environment records in `factory.db` (ADR 0180, ADR 0182, ADR 0241).

Only `env/<repo>/` records live here. The shared Factory record store keeps the path and SHA-256
compare-and-swap contract and the `factory_project_records` table name, so existing rows remain untouched
while removed `projects/` rows are neither read nor written. Encrypted environment files stay age
ciphertext; only the Factory Host holds the keys that decrypt them, and an enabled Secrets Store holds the
plain-text env records instead (ADR 0241).
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from sandbox import secrets_store
from sandbox.factory_db import FactoryDatabase
from sandbox.factory_records import FactoryRecordStore, ImportReport
from sandbox.secrets_store import _records as secrets_store_records

if TYPE_CHECKING:
    from sandbox.config_store import CentralConfigStore

PROJECT_ROOTS = ("env",)
_RETIRED_RECORD_NAMES = frozenset({"features.yml", "comparison.yml", "vercel.yml"})


def _config_env_paths(config: CentralConfigStore) -> list[str]:
    """Every stored file under env/, from the tree when the store offers one, else one directory level."""
    list_tree = getattr(config, "list_tree", None)
    if callable(list_tree):
        entries = list_tree()
        return sorted(
            str(entry["path"])
            for entry in entries
            if entry.get("type") == "blob"
            and str(entry.get("path", "")).startswith("env/")
            and len(str(entry["path"]).split("/")) >= 3
        )
    paths: list[str] = []
    try:
        repos = config.list_directory("env")
    except Exception:  # noqa: BLE001 - an absent env directory is an empty environment store
        return []
    for repo_entry in repos:
        repo = str(repo_entry.get("name") or "")
        if repo_entry.get("type") != "dir" or not repo:
            continue
        for entry in config.list_directory(f"env/{repo}"):
            name = str(entry.get("name") or "")
            if entry.get("type") == "file" and name:
                paths.append(f"env/{repo}/{name}")
    return sorted(paths)


class ProjectRecordStore(FactoryRecordStore):
    """The `factory.db` file store for repository environment records, with compare-and-swap writes."""

    def __init__(self, database: FactoryDatabase | str | os.PathLike[str]):
        super().__init__(database, PROJECT_ROOTS)

    def _validated(self, path: str, *, allow_root: bool = False) -> str:
        clean = super()._validated(path, allow_root=allow_root)
        if any(part in _RETIRED_RECORD_NAMES for part in clean.split("/")):
            raise ValueError("Retired project records are not part of the environment record store.")
        return clean

    def read(self, path: str):
        if secrets_store.enabled() and secrets_store_records.is_env_record_path(path):
            return secrets_store_records.stored_read(path)
        return super().read(path)

    def write(self, path: str, content: bytes, message: str, *, expected_sha: str | None = None):
        if secrets_store.enabled() and secrets_store_records.is_env_record_path(path):
            return secrets_store_records.stored_write(path, content)
        return super().write(path, content, message, expected_sha=expected_sha)

    def delete(self, path: str, expected_sha: str, message: str) -> None:
        if secrets_store.enabled() and secrets_store_records.is_env_record_path(path):
            secrets_store_records.stored_delete(path)
        super().delete(path, expected_sha, message)

    def read_legacy(self, path: str):
        """The store's own row, for the retirement that removes it (ADR 0241)."""
        return FactoryRecordStore.read(self, path)

    def delete_legacy(self, path: str, expected_sha: str, message: str) -> None:
        FactoryRecordStore.delete(self, path, expected_sha, message)

    def import_from(self, config: CentralConfigStore) -> ImportReport:
        """Copy old config-store environment files once, never overwriting a host record that differs."""
        return self.import_paths(config, _config_env_paths(config))


def default_project_record_store() -> ProjectRecordStore:
    """The process-wide environment record store on the same `factory.db` as the Factory Backend."""
    from sandbox.apps._store import get_default_store

    return ProjectRecordStore(get_default_store().database)


__all__ = ["ImportReport", "ProjectRecordStore", "default_project_record_store"]
