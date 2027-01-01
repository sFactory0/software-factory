"""The removed Factory Test User (ADR 0259): no keys, read route, or credential action remains."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from sandbox._credential_digest import credential_digest
from sandbox.apps._store import set_default_store
from sandbox.factory_db import FactoryDatabase
from sandbox.host_config import REGISTRY, HostConfig
from sandbox.host_config import _validators as validators
from sandbox.sandbox_credentials import _routes as credential_routes
from sandbox.sandbox_credentials._store import SandboxCredentialStore
from sandbox.web import app as web_app, create_app

pytestmark = pytest.mark.slow_sandbox

KEYS = (
    "factory_test_user_enabled", "factory_test_user_email", "factory_test_user_name", "factory_test_user_password",
)


@pytest.fixture
def harness(monkeypatch, tmp_path, config):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    credentials = SandboxCredentialStore(FactoryDatabase(tmp_path / "factory.db"))
    monkeypatch.setattr(credential_routes, "_store", lambda: credentials)
    monkeypatch.setattr("sandbox.sandbox_credentials._store.default_sandbox_credential_store", lambda: credentials)
    set_default_store(config.store)
    with TestClient(create_app()) as operator:
        operator.auth = ("operator", "private-password")
        with TestClient(create_app()) as sandbox:
            yield operator, sandbox, config, credentials
    set_default_store(None)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_the_removed_keys_types_and_validators_are_absent(harness):
    operator, _, config, _ = harness
    assert not {key.name for key in REGISTRY.keys} & set(KEYS)
    assert all(key.type != "boolean" and key.section != "workspace" for key in REGISTRY.keys)
    assert not hasattr(validators, "boolean") and not hasattr(validators, "login_password")
    assert not any(hasattr(key, "masked_hint") for key in REGISTRY.keys)
    for key in KEYS:
        with pytest.raises(KeyError):
            config.save(key, "value")
    listing = operator.get("/api/host-config")
    assert listing.status_code == 200
    assert not set(KEYS) & {item["key"] for part in listing.json().values() for item in part}
    for key in KEYS:
        assert operator.put(f"/api/host-config/{key}", json={"value": "whatever"}).status_code == 404
        assert operator.delete(f"/api/host-config/{key}").status_code == 404


def test_the_removed_route_is_absent_for_the_dashboard_and_sandboxes(harness):
    operator, sandbox, _, _ = harness
    assert "/api/factory-test-user" not in web_app.openapi()["paths"]
    assert operator.get("/api/factory-test-user").status_code == 404
    issued = operator.post("/api/sandbox-credentials", json={"repository": None, "actions": ["agent-feedback"]})
    assert issued.status_code == 201
    response = sandbox.get("/api/factory-test-user", headers=_bearer(issued.json()["credential"]))
    assert response.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"repository": None, "actions": ["factory-test-user"]},
        {"repository": "example-org/my-app", "actions": ["project-records", "factory-test-user"]},
    ],
)
def test_issuing_the_removed_action_is_refused(harness, body):
    operator, _, _, _ = harness
    response = operator.post("/api/sandbox-credentials", json=body)
    assert response.status_code == 400
    assert "factory-test-user" not in response.text


def test_the_store_refuses_the_removed_action(harness):
    _, _, _, credentials = harness
    with pytest.raises(ValueError, match="supports only"):
        credentials.issue(None, ("factory-test-user",))
    with pytest.raises(ValueError, match="supports only"):
        credentials.issue("example-org/my-app", ("project-records", "factory-test-user"))


def test_a_stored_legacy_credential_loses_the_removed_action(harness):
    operator, sandbox, _, credentials = harness
    credential_id, secret = "credlegacy", "legacy-secret-value"
    with credentials.database.transaction() as connection:
        connection.execute(
            "INSERT INTO sandbox_credentials (id, digest, repository, actions) VALUES (?, ?, ?, ?)",
            (
                credential_id,
                credential_digest(credential_id, secret),
                "",
                json.dumps(["agent-feedback", "factory-test-user"]),
            ),
        )

    scope = credentials.verify(f"{credential_id}.{secret}")

    assert scope is not None and scope.actions == frozenset({"agent-feedback"})
    assert sandbox.get("/api/factory-test-user", headers=_bearer(f"{credential_id}.{secret}")).status_code == 404
    listing = operator.get("/api/sandbox-credentials").json()["credentials"]
    assert next(item for item in listing if item["id"] == credential_id)["actions"] == ["agent-feedback"]
