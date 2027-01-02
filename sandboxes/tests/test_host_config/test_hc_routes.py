"""Authenticated routes: status codes, no-store caching, and secret confidentiality over HTTP."""

import logging

import pytest
from fastapi.testclient import TestClient

from host_config_support import ED25519, OTHER_SECRET, SECRET, Rejected, Unavailable
from sandbox.apps._store import set_default_store
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


URL = "/api/host-config"


@pytest.fixture
def client(config, monkeypatch):
    set_default_store(config.store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        client.config = config
        yield client
    set_default_store(None)


def no_store(response):
    assert response.headers["cache-control"] == "no-store"
    return response


def test_every_route_requires_basic_auth_and_changes_nothing_without_it(client):
    client.auth = None
    assert client.get(URL).status_code == 401
    assert client.put(f"{URL}/git_name", json={"value": "Ada"}).status_code == 401
    assert client.delete(f"{URL}/git_name").status_code == 401
    assert client.post(f"{URL}/ssh-key/rotate").status_code == 401
    assert client.config.resolve("git_name") is None


def test_settings_return_their_values_and_credentials_return_only_a_hint(client):
    no_store(client.put(f"{URL}/git_name", json={"value": " Ada Lovelace "}))
    saved = no_store(client.put(f"{URL}/test_token", json={"value": SECRET}))
    assert saved.status_code == 200
    assert saved.json()["item"]["hint"] == "…abcd" and "value" not in saved.json()["item"]
    listing = no_store(client.get(URL))
    body = listing.json()
    by_key = {item["key"]: item for part in body.values() for item in part}
    assert by_key["git_name"]["value"] == "Ada Lovelace" and by_key["git_name"]["source"] == "saved"
    assert by_key["test_token"]["hint"] == "…abcd" and by_key["test_token"]["configured"] is True
    for response in (saved, listing):
        assert SECRET not in response.text


def test_a_delete_removes_the_value_and_reports_whether_one_existed(client):
    client.put(f"{URL}/test_token", json={"value": SECRET})
    first = no_store(client.delete(f"{URL}/test_token"))
    assert first.json()["removed"] is True and first.json()["item"]["configured"] is False
    assert SECRET not in first.text
    assert client.delete(f"{URL}/test_token").json()["removed"] is False
    assert client.config.resolve("test_token") is None


def test_validators_reject_bad_input_with_422_and_store_nothing(client):
    for key, value in (("timezone", "Mars/Olympus"), ("git_email", "ada")):
        response = no_store(client.put(f"{URL}/{key}", json={"value": value}))
        assert response.status_code == 422 and isinstance(response.json()["detail"], str)
        assert client.config.resolve(key) is None
    assert client.put(f"{URL}/ssh_public_key", json={"value": ED25519}).status_code == 404
    assert client.delete(f"{URL}/ssh_public_key").status_code == 404


def test_malformed_bodies_never_echo_the_submitted_value(client):
    for body in ({"value": 12345678901234}, {"value": ["a", SECRET]}, {}):
        response = client.put(f"{URL}/test_token", json=body)
        assert response.status_code == 422 and SECRET not in response.text and "12345678901234" not in response.text
    too_long = client.put(f"{URL}/test_token", json={"value": SECRET * 1000})
    assert too_long.status_code == 422 and SECRET not in too_long.text


def test_unknown_keys_are_404(client):
    assert client.put(f"{URL}/nope", json={"value": "x"}).status_code == 404
    assert client.delete(f"{URL}/nope").status_code == 404


@pytest.mark.parametrize("failure, code", [(Rejected("The service rejected the token."), 422), (Unavailable("The service is unreachable."), 503)])
def test_a_failed_verification_maps_the_verdict_and_keeps_the_stored_value(client, verify, failure, code):
    client.put(f"{URL}/test_token", json={"value": SECRET})
    verify.outcome = failure
    response = no_store(client.put(f"{URL}/test_token", json={"value": OTHER_SECRET}))
    assert response.status_code == code and OTHER_SECRET not in response.text
    assert client.config.resolve("test_token") == SECRET


def test_an_unexpected_failure_is_generic_and_leaks_neither_value_nor_log(client, verify, caplog):
    caplog.set_level(logging.DEBUG)
    verify.outcome = RuntimeError(f"boom {OTHER_SECRET}")
    response = no_store(client.put(f"{URL}/test_token", json={"value": OTHER_SECRET}))
    assert response.status_code == 503 and OTHER_SECRET not in response.text
    assert OTHER_SECRET not in caplog.text and SECRET not in caplog.text


def test_retired_github_token_routes_are_404_and_names_are_not_accepted(client):
    from sandbox.host_config import REGISTRY
    assert "gh_token" not in {key.name for key in REGISTRY.keys}
    for key in ("gh_token", "gh_org_name"):
        assert client.put(f"{URL}/{key}", json={"value": "ghp_synthetic"}).status_code == 404
        assert client.delete(f"{URL}/{key}").status_code == 404
    missing = client.put(f"{URL}/github_app_private_key", json={"value": "ghp_synthetic"})
    assert missing.status_code == 422 and "ghp_synthetic" not in missing.text
