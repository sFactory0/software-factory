"""The Factory Config Store: the pinned Factory Host key, kept on the Factory Host (ADR 0211).

The GitHub `config` repository keeps only the Caddy backup and the pre-migration archive. Nothing reads
`factory-host/` from GitHub after the one-time import, which `POST /api/project-records/import` runs.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from sandbox.factory_db import FactoryDatabase

from ._store import FactoryRecordStore, ImportReport

if TYPE_CHECKING:
    from sandbox.config_store import CentralConfigStore

CONFIG_ROOTS = ("factory-host",)
KNOWN_HOSTS_PATH = "factory-host/known_hosts"


class ConfigRecordStore(FactoryRecordStore):
    """The Factory Config Store over `factory.db`: `factory-host/known_hosts`."""

    def __init__(self, database: FactoryDatabase | str | os.PathLike[str]):
        super().__init__(database, CONFIG_ROOTS)

    def import_from(self, config: CentralConfigStore) -> ImportReport:
        """Copy the pinned key from the GitHub `config` repository, once and idempotently."""
        return self.import_paths(config, [KNOWN_HOSTS_PATH])


def default_config_record_store() -> ConfigRecordStore:
    """The process-wide Factory Config Store on the same `factory.db` as the Factory Backend."""
    from sandbox.apps._store import get_default_store

    return ConfigRecordStore(get_default_store().database)


__all__ = ["CONFIG_ROOTS", "KNOWN_HOSTS_PATH", "ConfigRecordStore", "default_config_record_store"]
