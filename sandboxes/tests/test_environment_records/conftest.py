"""Environment-record tests use synthetic Factory Host settings so they never depend on an operator's .env."""

import pytest


@pytest.fixture(autouse=True)
def synthetic_factory_host_settings(monkeypatch):
    monkeypatch.setenv("MODAL_SANDBOX_ENDPOINT_URL", "https://factory-host.invalid")
    monkeypatch.setenv("WEB_UI_USERNAME", "unit-test")
    monkeypatch.setenv("WEB_UI_PASSWORD", "unit-test-password")
