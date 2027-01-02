"""Factory-managed sandbox SSH key pair: generate, persist, rotate, and inspect."""

from __future__ import annotations

import base64
import hashlib
from typing import Any

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import _state
from ._errors import Rejected

PUBLIC_KEY = "ssh_public_key"
PRIVATE_KEY = "sandbox_ssh_private_key"
COMMENT = "software-factory"


def generate_keypair() -> tuple[str, str]:
    """Return a fresh unencrypted OpenSSH Ed25519 private key and its public key line."""
    private = Ed25519PrivateKey.generate()
    private_text = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.OpenSSH,
        serialization.NoEncryption(),
    ).decode("ascii")
    public_text = public_key_from_private(private_text)
    return private_text, public_text


def public_key_from_private(private_text: str) -> str:
    """Derive the OpenSSH public key line from a stored private key."""
    try:
        loaded = serialization.load_ssh_private_key(private_text.encode("ascii"), password=None)
        public = loaded.public_key().public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
        ).decode("ascii")
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise Rejected("The stored sandbox SSH private key is not a valid unencrypted OpenSSH key.") from exc
    return f"{public} {COMMENT}"


def public_key_fingerprint(public_key: str) -> str | None:
    """Return the OpenSSH SHA256 fingerprint of a public key line, or None when malformed."""
    parts = public_key.strip().split()
    if len(parts) < 2:
        return None
    try:
        blob = base64.b64decode(parts[1], validate=True)
    except ValueError:
        return None
    digest = hashlib.sha256(blob).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def _registered(config) -> bool:
    names = {key.name for key in config.registry.keys}
    return {PUBLIC_KEY, PRIVATE_KEY} <= names


def _entry(config, name: str):
    """Read one stored entry without triggering import-once writes or seeding."""
    key = config.registry.get(name)
    record_name = _state.record_name(key)
    with config.store._tx(read_only=True) as conn:
        record = config.store._db_get_singleton(conn, record_name, _state.Record)
    return record.entries.get(name) if record is not None else None


def _put_keypair(config, private_key: str, public_key: str) -> None:
    public_def = config.registry.get(PUBLIC_KEY)
    private_def = config.registry.get(PRIVATE_KEY)
    public_value = public_def.validate(public_key)
    private_value = private_def.validate(private_key)
    with config.store._tx() as conn:
        _state._protect_files(config.store)
        settings = config.store._db_get_singleton(conn, _state.SETTINGS_RECORD, _state.Record)
        credentials = config.store._db_get_singleton(conn, _state.CREDENTIALS_RECORD, _state.Record)
        settings = settings.model_copy(deep=True) if settings else _state.Record()
        credentials = credentials.model_copy(deep=True) if credentials else _state.Record()
        for record, name, value in (
            (settings, PUBLIC_KEY, public_value),
            (credentials, PRIVATE_KEY, private_value),
        ):
            if name not in record.seeded:
                record.seeded.append(name)
            record.entries[name] = _state.Entry(value=value)
        config.store._db_put_singleton(conn, _state.SETTINGS_RECORD, settings)
        config.store._db_put_singleton(conn, _state.CREDENTIALS_RECORD, credentials)


def _config(config):
    if config is not None:
        return config
    from ._service import HostConfig

    return HostConfig()


def rotate_sandbox_ssh_key(config=None) -> tuple[str, str]:
    """Generate a fresh key pair and replace the stored public and private keys atomically."""
    config = _config(config)
    if not _registered(config):
        raise KeyError(PUBLIC_KEY)
    private_key, public_key = generate_keypair()
    _put_keypair(config, private_key, public_key)
    return private_key, public_key


def ensure_sandbox_ssh_key(config=None) -> str | None:
    """Ensure a generated key exists without overwriting a legacy manually saved public key.

    A stored private key wins and repairs a missing or stale public setting. With only a public
    setting (the legacy manual entry) nothing is generated. With neither, a new pair is stored
    silently and only its public key is returned.
    """
    config = _config(config)
    if not _registered(config):
        return None
    private_entry = _entry(config, PRIVATE_KEY)
    public_entry = _entry(config, PUBLIC_KEY)
    if private_entry is not None:
        try:
            public_key = public_key_from_private(private_entry.value)
        except Rejected:
            private_key, public_key = generate_keypair()
            _put_keypair(config, private_key, public_key)
            return public_key
        if public_entry is None or public_entry.value != public_key:
            _put_keypair(config, private_entry.value, public_key)
        return public_key
    if public_entry is not None:
        return None
    private_key, public_key = generate_keypair()
    _put_keypair(config, private_key, public_key)
    return public_key


def stored_sandbox_ssh_private_key(config=None) -> str | None:
    """The stored generated private key, or None for a missing or legacy-only configuration."""
    config = _config(config)
    if not _registered(config):
        return None
    entry = _entry(config, PRIVATE_KEY)
    return entry.value if entry is not None else None


def sandbox_ssh_key_status(config=None) -> dict[str, Any]:
    """Read-only status for preflight and the dashboard: managed, legacy, or missing."""
    config = _config(config)
    if not _registered(config):
        return {"state": "missing", "public_key": None, "fingerprint": None}
    private_entry = _entry(config, PRIVATE_KEY)
    public_entry = _entry(config, PUBLIC_KEY)
    return status_from_values(
        private_entry.value if private_entry is not None else None,
        public_entry.value if public_entry is not None else None,
    )


def status_from_values(private_value: str | None, public_value: str | None) -> dict[str, Any]:
    """Classify stored key values: generated managed pair, legacy public key, or missing."""
    if private_value:
        try:
            public_key = public_key_from_private(private_value)
        except Rejected:
            return {"state": "missing", "public_key": None, "fingerprint": None}
        return {"state": "managed", "public_key": public_key, "fingerprint": public_key_fingerprint(public_key)}
    if public_value:
        return {
            "state": "legacy",
            "public_key": public_value,
            "fingerprint": public_key_fingerprint(public_value),
        }
    return {"state": "missing", "public_key": None, "fingerprint": None}
