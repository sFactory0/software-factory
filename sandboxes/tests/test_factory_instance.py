"""A Factory Host stack must declare its role and data directory, and refuses to start without them (issue #765)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sandbox.apps import _sqlite
from sandbox.factory_instance import require_data_dir, require_instance_identity, require_instance_role
from sandbox.server import create_server_app

PRODUCTION = {"FACTORY_INSTANCE_ROLE": "live", "FACTORY_DATA_DIR": "/opt/sandbox-dashboard/.data"}


@pytest.mark.parametrize("environ", [{}, {"FACTORY_INSTANCE_ROLE": ""}, {"FACTORY_INSTANCE_ROLE": "   "}])
def test_an_unset_or_blank_role_is_refused_with_a_clear_message(environ):
    with pytest.raises(RuntimeError, match="FACTORY_INSTANCE_ROLE is not set"):
        require_instance_role(environ)


def test_an_unknown_role_is_refused_and_the_valid_roles_are_named():
    with pytest.raises(RuntimeError, match="must be one of live, staging; got 'production'"):
        require_instance_role({"FACTORY_INSTANCE_ROLE": "production"})


@pytest.mark.parametrize(("raw", "expected"), [("live", "live"), (" Staging ", "staging"), ("LIVE", "live")])
def test_a_known_role_is_normalized(raw, expected):
    assert require_instance_role({"FACTORY_INSTANCE_ROLE": raw}) == expected


@pytest.mark.parametrize("environ", [{}, {"FACTORY_DATA_DIR": ""}, {"FACTORY_DATA_DIR": "  "}])
def test_an_unset_or_blank_data_directory_is_refused(environ):
    with pytest.raises(RuntimeError, match="FACTORY_DATA_DIR is not set"):
        require_data_dir(environ)


def test_the_declared_role_and_data_directory_are_both_required_together():
    assert require_instance_identity(PRODUCTION) == ("live", Path("/opt/sandbox-dashboard/.data"))
    with pytest.raises(RuntimeError, match="FACTORY_DATA_DIR is not set"):
        require_instance_identity({"FACTORY_INSTANCE_ROLE": "live"})
    with pytest.raises(RuntimeError, match="FACTORY_INSTANCE_ROLE is not set"):
        require_instance_identity({"FACTORY_DATA_DIR": "/opt/factory-preview/.data"})


def test_the_data_directory_is_taken_exactly_as_declared(tmp_path):
    declared = tmp_path / "preview" / ".data"
    assert require_data_dir({"FACTORY_DATA_DIR": str(declared)}) == declared


def test_the_backend_refuses_to_start_without_a_role(tmp_path, monkeypatch):
    monkeypatch.delenv("FACTORY_INSTANCE_ROLE", raising=False)
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / ".data"))
    with pytest.raises(RuntimeError, match="FACTORY_INSTANCE_ROLE is not set"):
        with TestClient(create_server_app(db_path=tmp_path / "factory.db")):
            pass
    assert not (tmp_path / "factory.db").exists()


def test_the_backend_refuses_to_start_without_a_data_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_INSTANCE_ROLE", "live")
    monkeypatch.delenv("FACTORY_DATA_DIR", raising=False)
    with pytest.raises(RuntimeError, match="FACTORY_DATA_DIR is not set"):
        with TestClient(create_server_app(db_path=tmp_path / "factory.db")):
            pass


def test_the_deployment_stack_is_unavailable_when_the_role_is_unset(monkeypatch):
    from sandbox.deployment_stack import _service

    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.delenv("FACTORY_LOCAL_FACTORY", raising=False)
    monkeypatch.delenv("FACTORY_INSTANCE_ROLE", raising=False)
    assert _service._available() is False
    monkeypatch.setenv("FACTORY_INSTANCE_ROLE", "live")
    assert _service._available() is True
    monkeypatch.setenv("FACTORY_INSTANCE_ROLE", "staging")
    assert _service._available() is False


def test_the_state_database_resolves_only_from_the_declared_data_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("FACTORY_STATE_DB_PATH", raising=False)
    monkeypatch.delenv("FACTORY_STATE_DIR", raising=False)
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / "declared"))
    assert _sqlite.resolve_cli_db_path() == tmp_path / "declared" / "factory.db"


def test_the_state_database_refuses_to_pick_a_directory_that_exists(tmp_path, monkeypatch):
    # No existence-based default (acceptance 8): with no declared directory, directories on disk never select a factory.
    for name in ("FACTORY_STATE_DB_PATH", "FACTORY_STATE_DIR", "FACTORY_DATA_DIR"):
        monkeypatch.delenv(name, raising=False)
    container_dir = tmp_path / "app-data"
    local_dir = tmp_path / "home-state"
    container_dir.mkdir()
    local_dir.mkdir()
    monkeypatch.setattr(_sqlite, "CONTAINER_DATA_DIR", container_dir)
    monkeypatch.setattr(_sqlite, "LOCAL_STATE_FALLBACK_DIR", local_dir)
    with pytest.raises(RuntimeError, match="FACTORY_DATA_DIR"):
        _sqlite.resolve_cli_db_path()
