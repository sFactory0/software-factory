"""Deep interface: resolve, view, save, and remove registered values; credentials are write-only."""

from collections.abc import Mapping

from . import _state
from ._errors import Rejected, Unavailable
from ._registry import REGISTRY, Key, Registry, launch_scope_allows
from ._state import Entry
from .._masking import mask_hint


class HostConfig:
    def __init__(self, store=None, registry: Registry | None = None, environ: Mapping[str, str] | None = None):
        if store is None:
            from sandbox.apps._store import get_default_store
            store = get_default_store()
        self.store = store
        # Resolved per call, not bound as a default, so the registry is a seam tests can replace.
        self.registry = registry or REGISTRY
        self._environ = environ

    def _entry(self, key: Key) -> Entry | None:
        return _state.read(self.store, key, self._environ)

    def resolve(self, name: str) -> str | None:
        """The stored value, else the key's default, else ``None``. The environment is read only to seed once."""
        key = self.registry.get(name)
        entry = self._entry(key)
        return entry.value if entry else key.default_value()

    def saved_for(self, names: tuple[str, ...]) -> str | None:
        """The registered key that feeds one of ``names`` and holds a stored value, else ``None`` (ADR 0227, decision 4).

        Presence asks only whether a value is stored. It never returns the value, so no caller can display one.
        """
        wanted = set(names)
        for key in self.registry.keys:
            feeds = {key.launch_env, *key.seed_env} - {None}
            if wanted & feeds and self._entry(key) is not None:
                return key.name
        return None

    def view(self, name: str) -> dict:
        key = self.registry.get(name)
        entry = self._entry(key)
        view = {
            "key": key.name, "label": key.label, "type": key.type, "secret": key.secret,
            "exportable": key.exportable, "section": key.section, "configured": False, "source": None, "updated_at": None,
            "managed": key.managed,
            "sandbox_type": key.sandbox_type, "options": [{"value": value, "label": label} for value, label in key.choices],
        }
        if entry is not None:
            view.update(configured=True, source="imported" if entry.imported else "saved", updated_at=entry.updated_at)
        elif not key.secret and key.default_value() is not None:
            view.update(configured=True, source="default")
        if key.secret:
            view["hint"] = mask_hint(entry.value) if entry else None
            if key.public_value is not None and entry is not None:
                try:
                    view["public_key"] = key.public_value(entry.value)
                except Exception:  # noqa: BLE001 - a malformed legacy value must not break the settings view
                    pass
        else:
            view["value"] = entry.value if entry else key.default_value()
            if key.type == "ssh-public-key" and view["value"]:
                from ._sandbox_ssh_key import public_key_fingerprint

                view["fingerprint"] = public_key_fingerprint(view["value"])
        return view

    def view_all(self) -> dict:
        return {
            "settings": [self.view(key.name) for key in self.registry.settings() if not key.hidden],
            # A generated secret is the backend's own business: nothing in the dashboard shows, saves, or removes it.
            "credentials": [self.view(key.name) for key in self.registry.credentials() if not key.generated and not key.hidden],
        }

    def _operator_key(self, name: str) -> Key:
        key = self.registry.get(name)
        if key.generated or key.managed:
            raise KeyError(name)
        return key

    def _guard(self, key: Key, new: str | None) -> None:
        if key.guard is not None and new is not None:
            key.guard(self.resolve(key.name), new)

    def save(self, name: str, value: str, *, verify: bool = True) -> dict:
        key = self._operator_key(name)
        value = key.validate(value)
        self._guard(key, value)
        if verify and key.verify is not None:
            # Verify outside any database transaction; a failure never touches the stored value.
            try:
                key.verify(value)
            except Rejected as exc:
                raise Rejected(_without(str(exc), value)) from None
            except Unavailable as exc:
                raise Unavailable(_without(str(exc), value)) from None

        def store_value(record: _state.Record) -> None:
            if key.name not in record.seeded:
                record.seeded.append(key.name)
            record.entries[key.name] = Entry(value=value)

        _state.modify(self.store, _state.record_name(key), store_value)
        return self.view(name)

    def remove(self, name: str) -> bool:
        key = self._operator_key(name)
        self._guard(key, key.default_value())

        def drop(record: _state.Record) -> bool:
            # Marking the key seeded stops a later read from importing the environment again.
            if key.name not in record.seeded:
                record.seeded.append(key.name)
            return record.entries.pop(key.name, None) is not None

        return _state.modify(self.store, _state.record_name(key), drop)

    def purge(self, names) -> None:
        """Remove named entries from both records without requiring them to remain registered.

        Used to retire legacy runtime GitHub credentials once an App connection is verified and to purge the
        removed Factory Test User rows on startup (ADR 0259).
        """
        targets = tuple(names)
        for record_key in (_state.SETTINGS_RECORD, _state.CREDENTIALS_RECORD):
            def drop(record: _state.Record) -> bool:
                removed = False
                for name in targets:
                    if name not in record.seeded:
                        record.seeded.append(name)
                    if record.entries.pop(name, None) is not None:
                        removed = True
                return removed
            _state.modify(self.store, record_key, drop)

    def rotate_sandbox_ssh_key(self) -> dict:
        """Generate and store a new host-managed sandbox SSH key pair; return the private key once."""
        from ._sandbox_ssh_key import rotate_sandbox_ssh_key

        private_key, _ = rotate_sandbox_ssh_key(self)
        return {"item": self.view("ssh_public_key"), "private_key": private_key}

    def launch_env(self, *, admin: bool = False) -> dict[str, str | None]:
        """Launch variable -> resolved value (``None`` when unset or outside its declared scope)."""
        values = {}
        for key in self.registry.keys:
            if not key.launch_env:
                continue
            values[key.launch_env] = (
                self.resolve(key.name) if launch_scope_allows(key, admin) else None
            )
        return values


def _without(message: str, value: str) -> str:
    """A hook's message must be fixed text; drop it if it somehow carries the submitted value."""
    return "The value was refused." if value and value in message else message


def resolve(name: str) -> str | None:
    """Resolve ``name`` from the process-wide store; the entry point for launch paths and routes."""
    return HostConfig().resolve(name)


RETIRED_FACTORY_TEST_USER_KEYS = (
    "factory_test_user_enabled", "factory_test_user_email", "factory_test_user_name", "factory_test_user_password",
)


def purge_retired_factory_test_user(store) -> None:
    """Remove legacy Factory Test User rows once from both Host Configuration records (ADR 0259)."""
    config = HostConfig(store=store)
    for record_key in (_state.SETTINGS_RECORD, _state.CREDENTIALS_RECORD):
        with store._tx(read_only=True) as conn:
            record = store._db_get_singleton(conn, record_key, _state.Record)
        if record is not None and any(name in record.entries for name in RETIRED_FACTORY_TEST_USER_KEYS):
            config.purge(RETIRED_FACTORY_TEST_USER_KEYS)
            return
