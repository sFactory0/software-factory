"""Isolate Drive backup tests from an operator's Factory URL."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _factory_url(monkeypatch):
    monkeypatch.setenv("APPS_BASE_DOMAIN", "factory.example")
    monkeypatch.delenv("MODAL_SANDBOX_ENDPOINT_URL", raising=False)
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    yield
