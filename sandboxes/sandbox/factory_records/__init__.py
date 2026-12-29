"""The Factory Host's file records: repository environment records and the Factory Config Store (ADR 0180, ADR 0211, ADR 0246).

Both areas share one path and SHA-256 compare-and-swap implementation over `factory.db`. Each area keeps its own
roots: repository environment records hold only `env/`, and the Factory Config Store holds only `factory-host/` for
the pinned Factory Host key. Removed `projects/` rows stay in the table but no area reads or writes them. The GitHub
`config` repository is not a runtime store for either.
"""

from ._config import (
    CONFIG_ROOTS,
    KNOWN_HOSTS_PATH,
    ConfigRecordStore,
    default_config_record_store,
)
from ._routes import router as config_records_router
from ._store import RECORD_TABLE, FactoryRecordStore, ImportReport

__all__ = [
    "CONFIG_ROOTS",
    "KNOWN_HOSTS_PATH",
    "RECORD_TABLE",
    "ConfigRecordStore",
    "FactoryRecordStore",
    "ImportReport",
    "config_records_router",
    "default_config_record_store",
]
