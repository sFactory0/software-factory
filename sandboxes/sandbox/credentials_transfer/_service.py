"""Deep interface: export the credentials as an encrypted file, import one and report each item."""

import json
from datetime import datetime, timezone

from sandbox import age_passphrase
from sandbox.host_config import HostConfig, ModalProfiles
from sandbox.opencode import fetch_usage
from sandbox.sign_ins import SignIns

from . import _apply, _collect, _items

KIND = "software-factory-credentials-transfer"
SCHEMA_VERSION = 1
ANTIGRAVITY_WARNING = (
    "Antigravity Sign-ins are moved, not copied. Two Factories that share one refresh token may conflict, so remove "
    "these Sign-ins from the source Factory (Settings → Providers, Antigravity) now that they are here."
)


class NothingToTransfer(Exception):
    """This Factory holds no Connection or carried Sign-in."""


class InvalidTransfer(Exception):
    """The decrypted content is not a Credentials Transfer this Factory can read; the message is fixed text."""


class CredentialsTransfer:
    def __init__(
        self, store=None, config: HostConfig | None = None,
        modal: ModalProfiles | None = None, signs: SignIns | None = None,
        *, _crypto=age_passphrase, _fetch=fetch_usage,
    ):
        if store is None:
            from sandbox.apps._store import get_default_store
            store = get_default_store()
        self.store = store
        self.config = config or HostConfig(store)
        self.modal = modal or ModalProfiles(store)
        self.signs = signs or SignIns(store.database)
        # Private seams for orchestration tests; production callers use age_passphrase and OpenCode's usage endpoint.
        self._crypto = _crypto
        self._fetch = _fetch

    def export_file(self, passphrase: str) -> bytes:
        """The armored age file. Everything it holds is encrypted; no plaintext form of it is ever built beyond this call."""
        age_passphrase.check_passphrase(passphrase)  # before any credential is read
        items = _collect.collect(self.config, self.modal, self.signs)
        if not items:
            raise NothingToTransfer()
        stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        document = {"kind": KIND, "schema_version": SCHEMA_VERSION, "exported_at": stamp, "items": items}
        plain = json.dumps(document, sort_keys=True).encode("utf-8")
        del document, items
        return self._crypto.encrypt(plain, passphrase, armored=True)

    def import_file(self, data: bytes, passphrase: str) -> dict:
        """Apply each item of the file on its own and return a per-item report. A file that cannot be opened stores nothing."""
        raw_items = _read(self._crypto.decrypt(data, passphrase))
        results = []
        modal_before = bool(self.modal.entries())
        file_default = next((i.get("name") for i in raw_items if isinstance(i, dict) and i.get("type") == "modal_profile" and i.get("default") is True), None)
        for index, raw in enumerate(raw_items):
            item = _items.parse(raw)
            kind = _items.kind_of(raw)
            label = _items.label_of(raw, index)
            if item is None:
                outcome = _apply.Outcome("skipped" if kind == "Item" else "failed",
                                         "This Factory does not know this kind of item." if kind == "Item" else "This item is incomplete or not valid.")
            else:
                outcome = self._apply(item)
            results.append({"id": f"{index}", "kind": kind, "label": outcome.label or label, "outcome": outcome.outcome, "detail": outcome.detail})
        _apply.keep_default(self.modal, file_default if isinstance(file_default, str) else None, modal_before)
        del raw_items
        warnings = [ANTIGRAVITY_WARNING] if any(r["kind"] == "Antigravity Sign-in" and r["outcome"] == "added" for r in results) else []
        return {"items": results, "warnings": warnings}

    def _apply(self, item) -> _apply.Outcome:
        if isinstance(item, _items.ModalProfileItem):
            return _apply.modal_profile(self.modal, item)
        if isinstance(item, _items.ConnectionItem):
            return _apply.connection(self.config, item)
        if isinstance(item, _items.AntigravityItem):
            return _apply.antigravity_sign_in(self.signs, item)
        return _apply.opencode_sign_in(self.signs, item, fetch=self._fetch)


def _read(plain: bytes) -> list:
    try:
        document = json.loads(plain)
    except ValueError:
        raise InvalidTransfer("This is not a Credentials Transfer file.") from None
    if not isinstance(document, dict) or document.get("kind") != KIND:
        raise InvalidTransfer("This is not a Credentials Transfer file.")
    version = document.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise InvalidTransfer("The file has no valid schema_version.")
    if version > SCHEMA_VERSION:
        raise InvalidTransfer(
            f"This file uses schema version {version}, but this Factory understands up to version {SCHEMA_VERSION}. "
            "Update this Factory, then import again."
        )
    items = document.get("items")
    if not isinstance(items, list) or len(items) > _items.MAX_ITEMS:
        raise InvalidTransfer("The file has no items, or too many.")
    return items
