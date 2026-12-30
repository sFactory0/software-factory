"""The Factory Test User (ADR 0234): write-only password, listed keys, validators, the read route, and its mint action."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from host_config_support import Rejected
from sandbox.apps._store import set_default_store
from sandbox.factory_db import FactoryDatabase
from sandbox.host_config import REGISTRY, _validators as validators
from sandbox.sandbox_credentials import _launch
from sandbox.sandbox_credentials import _routes as credential_routes
from sandbox.sandbox_credentials._store import SandboxCredentialStore
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox

PASSWORD = "correct-horse-battery"
KEYS = (
    "factory_test_user_enabled", "factory_test_user_email", "factory_test_user_name", "factory_test_user_password",
)


@pytest.fixture
def harness(monkeypatch, tmp_path, config):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    credentials = SandboxCredentialStore(FactoryDatabase(tmp_path / "sandbox-credentials.db"))
    monkeypatch.setattr(credential_routes, "_store", lambda: credentials)
    monkeypatch.setattr(
        "sandbox.sandbox_credentials._store.default_sandbox_credential_store", lambda: credentials
    )
    set_default_store(config.store)
    with TestClient(create_app()) as operator:
        operator.auth = ("operator", "private-password")
        with TestClient(create_app()) as sandbox:
            yield operator, sandbox, config, credentials
    set_default_store(None)


def _enable(config) -> None:
    config.save("factory_test_user_enabled", "true")
    config.save("factory_test_user_email", "tester@example.test")
    config.save("factory_test_user_name", "Factory Tester")
    config.save("factory_test_user_password", PASSWORD)


def _issue(operator: TestClient, actions: list[str], repository: str | None = None) -> str:
    response = operator.post("/api/sandbox-credentials", json={"repository": repository, "actions": actions})
    assert response.status_code == 201, response.text
    return response.json()["credential"]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# Keys and validators


def test_the_identity_is_listed_under_workspace_and_off_by_default(config):
    view = config.view_all()
    settings = {item["key"]: item for item in view["settings"]}
    credentials = {item["key"] for item in view["credentials"]}
    assert {"factory_test_user_enabled", "factory_test_user_email", "factory_test_user_name"} <= settings.keys()
    assert "factory_test_user_password" in credentials
    assert {settings[key]["section"] for key in KEYS[:3]} == {"workspace"}
    assert settings["factory_test_user_enabled"]["value"] == "false"
    assert config.resolve("factory_test_user_enabled") == "false"


def test_the_password_listing_shows_only_whether_it_is_saved(config):
    config.save("factory_test_user_password", PASSWORD)
    item = next(entry for entry in config.view_all()["credentials"] if entry["key"] == "factory_test_user_password")

    assert item["configured"] is True
    assert "hint" not in item and "value" not in item
    assert PASSWORD not in repr(config.view_all())


def test_the_password_is_a_write_only_secret_with_no_hint_and_no_export_or_launch(config):
    key = REGISTRY.get("factory_test_user_password")
    assert key.secret and not key.exportable and key.masked_hint is False
    assert key.launch_env is None and key.seed_env == ()

    _enable(config)
    view = config.view("factory_test_user_password")
    assert view["configured"] is True
    assert "hint" not in view and "value" not in view
    assert all(not name.startswith("FACTORY_TEST_USER") for name in config.launch_env())


def test_the_enabled_switch_accepts_only_true_or_false_in_one_spelling():
    assert validators.boolean(" True ") == "true"
    assert validators.boolean("false") == "false"
    with pytest.raises(Rejected):
        validators.boolean("yes")


def test_a_login_password_has_8_to_128_single_line_characters_and_is_never_stripped():
    assert validators.login_password(" spaced pass ") == " spaced pass "
    assert validators.login_password("x" * 128) == "x" * 128
    for value in ("short", "x" * 129, "line\nbreak1"):
        with pytest.raises(Rejected) as refused:
            validators.login_password(value)
        assert value not in str(refused.value)


# The read route


def test_the_route_returns_the_identity_only_to_the_factory_test_user_action(harness):
    operator, sandbox, config, _ = harness
    _enable(config)
    token = _issue(operator, ["factory-test-user"])

    response = sandbox.get("/api/factory-test-user", headers=_bearer(token))

    assert response.status_code == 200
    assert response.json() == {
        "enabled": True, "email": "tester@example.test", "name": "Factory Tester", "password": PASSWORD,
    }
    assert response.headers["cache-control"] == "no-store"


def test_a_disabled_identity_returns_no_password(harness):
    operator, sandbox, config, _ = harness
    config.save("factory_test_user_password", PASSWORD)
    token = _issue(operator, ["factory-test-user"])

    response = sandbox.get("/api/factory-test-user", headers=_bearer(token))

    assert response.status_code == 200
    assert response.json() == {"enabled": False}
    assert PASSWORD not in response.text


def test_an_enabled_identity_without_a_password_is_a_conflict_that_names_no_value(harness):
    operator, sandbox, config, _ = harness
    config.save("factory_test_user_enabled", "true")
    config.save("factory_test_user_email", "tester@example.test")
    token = _issue(operator, ["factory-test-user"])

    response = sandbox.get("/api/factory-test-user", headers=_bearer(token))

    assert response.status_code == 409
    assert response.headers["cache-control"] == "no-store"


def test_the_route_refuses_the_dashboard_login_and_every_other_action(harness):
    operator, sandbox, config, _ = harness
    _enable(config)
    project_token = _issue(operator, ["project-records", "agent-feedback"], "example-org/my-app")
    feedback_token = _issue(operator, ["agent-feedback"])

    assert operator.get("/api/factory-test-user").status_code == 403
    assert sandbox.get("/api/factory-test-user", headers=_bearer(project_token)).status_code == 403
    assert sandbox.get("/api/factory-test-user", headers=_bearer(feedback_token)).status_code == 403
    assert sandbox.get("/api/factory-test-user", headers={"Authorization": "Bearer cred-missing.secret"}).status_code == 401


def test_the_factory_test_user_action_reaches_no_other_route(harness):
    operator, sandbox, config, _ = harness
    _enable(config)
    token = _issue(operator, ["factory-test-user"])

    assert sandbox.get("/api/project-records/tree", headers=_bearer(token)).status_code == 403
    assert sandbox.get("/api/sandbox-credentials", headers=_bearer(token)).status_code == 403
    assert sandbox.get("/api/host-config", headers=_bearer(token)).status_code == 403


def test_a_revoked_factory_test_user_credential_is_refused(harness):
    operator, sandbox, config, _ = harness
    _enable(config)
    token = _issue(operator, ["factory-test-user"])
    credential_id = token.partition(".")[0]

    assert operator.delete(f"/api/sandbox-credentials/{credential_id}").status_code == 204
    assert sandbox.get("/api/factory-test-user", headers=_bearer(token)).status_code == 401


def test_the_dashboard_saves_the_password_without_echoing_it(harness):
    operator, _, _, _ = harness
    saved = operator.put("/api/host-config/factory_test_user_password", json={"value": PASSWORD})
    listing = operator.get("/api/host-config")

    assert saved.status_code == 200
    item = saved.json()["item"]
    assert item["configured"] is True and "hint" not in item and "value" not in item
    assert PASSWORD not in saved.text and PASSWORD not in listing.text


def test_a_refused_password_never_echoes_the_submitted_value(harness):
    operator, _, _, _ = harness
    refused = operator.put("/api/host-config/factory_test_user_password", json={"value": "short"})

    assert refused.status_code == 422
    assert "short" not in refused.text


# The mint: which launches carry the action


def _local_config(monkeypatch, extra: dict[str, str]) -> dict[str, str]:
    """A Factory Host launch config: the mint issues from the local store, as on the host."""
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.delenv("FACTORY_LOCAL_FACTORY", raising=False)
    return {"FACTORY_BACKEND_LOCAL": "1", "APPS_BASE_DOMAIN": "factory.example.com", **extra}


@pytest.mark.parametrize(
    ("repository", "admin", "expected"),
    [
        pytest.param("example-org/my-app", False, {"project-records", "agent-feedback", "factory-test-user"}, id="project"),
        pytest.param(None, False, {"agent-feedback", "factory-test-user"}, id="standalone"),
        pytest.param(
            "example-org/software-factory", False,
            {"project-records", "agent-feedback", "factory-test-user"}, id="software-factory-non-admin",
        ),
        pytest.param("example-org/my-app", True, {"project-records", "agent-feedback"}, id="admin-project"),
        pytest.param("example-org/software-factory", True, {"project-records", "agent-feedback"}, id="admin-repository"),
        pytest.param(None, True, {"agent-feedback"}, id="admin-standalone"),
    ],
)
def test_non_admin_launches_carry_the_action_and_admin_launches_do_not(
    monkeypatch, tmp_path, repository, admin, expected
):
    store = SandboxCredentialStore(FactoryDatabase(tmp_path / "sandbox-credentials.db"))
    monkeypatch.setattr("sandbox.sandbox_credentials._store.default_sandbox_credential_store", lambda: store)
    config = _local_config(monkeypatch, {"GH_ORG_NAME": "example-org"})

    env = _launch.mint_launch_credential(repository, config, admin=admin)

    assert store.verify(env["FACTORY_API_TOKEN"]).actions == frozenset(expected)
