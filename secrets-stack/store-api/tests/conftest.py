"""Shared fixtures for the Secrets Store API: isolated files, real SQLite and real age keys."""

from __future__ import annotations

import base64
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from sandbox.factory_db import FactoryDatabase
from secrets_store_api import _crypto
from secrets_store_api._app import create_app
from secrets_store_api._keyring import KeyRing
from secrets_store_api._settings import Settings
from secrets_store_api._store import SecretsStore

OPERATOR_USER = "admin"
OPERATOR_PASSWORD = "operator-password-for-tests"
BUNDLE_TOKEN = "bundle-token-for-tests"
GRANT_SECRET = b"grant-secret-for-tests"
REPO = "acme/app"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "data" / "secrets.db",
        key_path=tmp_path / "keys" / "age.key",
        operator_username=OPERATOR_USER,
        operator_password=OPERATOR_PASSWORD,
        bundle_token=BUNDLE_TOKEN,
        grant_secret=GRANT_SECRET,
    )


@pytest.fixture
def store(settings: Settings) -> SecretsStore:
    return SecretsStore(FactoryDatabase(settings.database_path))


@pytest.fixture
def keyring(settings: Settings) -> KeyRing:
    return KeyRing(settings.key_path)


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))


@pytest.fixture
def operator_headers() -> dict[str, str]:
    token = base64.b64encode(f"{OPERATOR_USER}:{OPERATOR_PASSWORD}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {token}"}


@pytest.fixture
def bundle_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {BUNDLE_TOKEN}"}


@pytest.fixture
def active_identity(keyring: KeyRing):
    """An installed key for store-level tests; the HTTP tests create keys through the API instead."""
    identity = _crypto.generate_identity()
    keyring.install(identity)
    return identity


__all__ = ["BUNDLE_TOKEN", "OPERATOR_PASSWORD", "OPERATOR_USER", "REPO"]
