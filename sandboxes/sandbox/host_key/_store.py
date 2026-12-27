"""The pinned key in the Factory Config Store: where it is, and how to reach that store. Public keys only (ADR 0211).

On the Factory Host the store is the local `factory.db` table. Elsewhere it is the operator's Basic-auth
`/api/config-records` API. A project sandbox has no access to it; a factory-repository sandbox gets its pin at launch.
"""

from __future__ import annotations

import os
from typing import Any

from sandbox.config import parse_env_file, resolve_factory_endpoint, resolve_factory_root, resolve_web_ui_credentials
from sandbox.factory_records import KNOWN_HOSTS_PATH

# One file; each line names its host, so several hosts can share it (ADR 0143).
STORE_PATH = KNOWN_HOSTS_PATH
CONFIG_RECORD_API = "/api/config-records"


class StoreNotConfigured(RuntimeError):
    """The Factory Config Store cannot be reached from here: no Factory Host address or operator login."""


def _dotenv() -> dict[str, str]:
    root = resolve_factory_root()
    return parse_env_file(root / ".env") if (root / ".env").is_file() else {}


def open_store() -> Any:
    """The Factory Config Store: the local table on a Factory Host, else the operator's Basic-auth API."""
    if os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        from sandbox.factory_records import default_config_record_store

        return default_config_record_store()
    endpoint = resolve_factory_endpoint({**_dotenv(), **os.environ})
    creds = resolve_web_ui_credentials(repo_root=resolve_factory_root(), enforce=False)
    user, password = creds.get("WEB_UI_USERNAME", ""), creds.get("WEB_UI_PASSWORD", "")
    if not endpoint or not user or not password:
        raise StoreNotConfigured(
            "the Factory Config Store lives on the Factory Host, so this command needs its address and the operator "
            "login: MODAL_SANDBOX_ENDPOINT_URL or APPS_BASE_DOMAIN, WEB_UI_USERNAME and WEB_UI_PASSWORD, in the "
            "environment or the factory-root .env"
        )
    # Imported here: the repository environment record store client imports host modules, and this module is imported by them.
    from sandbox.environment_records._remote_store import RemoteProjectRecordStore

    return RemoteProjectRecordStore(endpoint, user, password, api=CONFIG_RECORD_API)


def read_text(store: Any) -> str | None:
    """The stored file, or ``None`` when nothing was ever pinned."""
    stored = store.read(STORE_PATH)
    return None if stored is None else stored.content.decode("utf-8", errors="replace")


def write_text(store: Any, text: str, message: str) -> None:
    """Conditional write: a concurrent change makes it fail instead of overwriting."""
    store.upsert(STORE_PATH, text.encode("utf-8"), message)
