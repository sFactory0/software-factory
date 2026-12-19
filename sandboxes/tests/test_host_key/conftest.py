"""These tests exercise the real pin resolver: an isolated config directory, and a store that must be injected."""

import pytest


@pytest.fixture(autouse=True)
def pinned_factory_host(tmp_path, monkeypatch):
    """Overrides the global fixture that fakes the pin: here the real resolver runs, with no real store and no real HOME."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

    def no_real_store():
        raise AssertionError("A test reached for the real Factory Config Store; inject a fake one.")

    monkeypatch.setattr("sandbox.host_key._store.open_store", no_real_store)
