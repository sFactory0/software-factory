"""The Projects page shows environment names and masks, never values (ADR 0182)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sandbox.factory_db import FactoryDatabase
from sandbox.projects import _environments, _routes
from sandbox.projects._manifest import ProjectManifestStore
from sandbox.projects._record_store import ProjectRecordStore
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


def _records(tmp_path) -> ProjectRecordStore:
    return ProjectRecordStore(FactoryDatabase(tmp_path / "factory.db"))


def test_environment_names_are_listed_with_a_fixed_mask(tmp_path, monkeypatch):
    records = _records(tmp_path)
    ProjectManifestStore(records).register("my-app")
    records.write("env/my-app/default.env", b"DEFAULT-CIPHERTEXT", "create")
    records.write("env/my-app/staging.env", b"STAGING-CIPHERTEXT", "create")
    monkeypatch.setattr("sandbox.env_store.resolve_age_key", lambda key=None: "AGE-KEY")
    monkeypatch.setattr(
        "sandbox.env_store.decrypt_sops_payload",
        lambda ciphertext, age_private_key=None, target_filename=None: (
            "API_KEY=secret-value\nDATABASE_URL=postgres://secret\n"
        ),
    )

    @dataclass
    class Staging:
        values: dict[str, str]

    monkeypatch.setattr(
        "sandbox.staging_env.read_staging_env",
        lambda store, repo, **kwargs: Staging({"DATABASE_URL": "postgres://secret"}),
    )

    environments = _environments.project_environments("my-app", records)
    assert [item["name"] for item in environments] == ["default.env", "staging.env"]
    assert environments[0]["variables"] == [
        {"name": "API_KEY", "masked_value": _environments.MASK},
        {"name": "DATABASE_URL", "masked_value": _environments.MASK},
    ]
    assert environments[1]["variables"] == [
        {"name": "DATABASE_URL", "masked_value": _environments.MASK}
    ]
    assert "secret-value" not in str(environments)
    assert "DEFAULT-CIPHERTEXT" not in str(environments)


def test_detail_route_returns_environment_names_without_values(tmp_path, monkeypatch):
    records = _records(tmp_path)
    ProjectManifestStore(records).register("my-app")
    monkeypatch.setattr(_routes, "default_project_record_store", lambda: records)
    monkeypatch.setattr(
        _routes,
        "project_environments",
        lambda repo, store: [
            {
                "name": "default.env",
                "variables": [{"name": "API_KEY", "masked_value": "••••••••"}],
                "error": None,
            }
        ],
    )
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as http:
        http.auth = ("operator", "private-password")
        response = http.get("/api/projects/my-app/detail")
    assert response.status_code == 200
    body = response.json()
    assert body["environments"] == [
        {
            "name": "default.env",
            "variables": [{"name": "API_KEY", "masked_value": "••••••••"}],
            "error": None,
        }
    ]
