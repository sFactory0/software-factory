"""Isolate Drive backup tests from an operator's Factory URL, and share one encrypted restore archive."""

from __future__ import annotations

import pytest

from .support import PASSPHRASE, seed_usage


@pytest.fixture(autouse=True)
def _factory_url(monkeypatch):
    monkeypatch.setenv("APPS_BASE_DOMAIN", "factory.example")
    monkeypatch.delenv("MODAL_SANDBOX_ENDPOINT_URL", raising=False)
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    yield


@pytest.fixture(scope="session")
def restored_archive(tmp_path_factory) -> bytes:
    """Immutable ciphertext: one real age archive of the 'restored' usage, encrypted once per session.

    Each restore test writes or posts these bytes into its own state, so the passphrase encryption is not repeated.
    """
    source = seed_usage(tmp_path_factory.mktemp("source"), "restored")
    archive = tmp_path_factory.mktemp("archive") / "restore.tar.gz.age"
    source.backup_archive(archive, PASSPHRASE)
    return archive.read_bytes()
