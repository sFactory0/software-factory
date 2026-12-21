"""The Factory Database browser: a read-only, credential-masked, bounded view of factory.db (ADR 0229)."""

from ._browse import ROW_LIMIT, UnknownColumn, UnknownRow, UnknownTable, cell_detail, overview, table_page
from ._policy import is_credential_name, mask_json, mask_singleton, mask_text
from ._routes import router as factory_database_router

__all__ = [
    "ROW_LIMIT",
    "UnknownColumn",
    "UnknownRow",
    "UnknownTable",
    "cell_detail",
    "factory_database_router",
    "is_credential_name",
    "mask_json",
    "mask_singleton",
    "mask_text",
    "overview",
    "table_page",
]
