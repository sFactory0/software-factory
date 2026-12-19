"""Authenticated Modal Profile routes: statuses, no-store caching, and token confidentiality over HTTP."""

import logging

import pytest
from fastapi.testclient import TestClient

from modal_profile_support import EVERY_SECRET, ID, OTHER_ID, OTHER_SECRET, SECRET, THIRD_ID, THIRD_SECRET, Rejected, Unavailable, workspace
from sandbox.apps._store import set_default_store
from sandbox.host_config import ModalProfiles
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


URL = "/api/host-config/modal-profiles"


@pytest.fixture
def client(profiles, monkeypatch, verifier, probe):
    set_default_store(profiles.store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    # The routes build their own service over the default store; give it the fakes.
    original = ModalProfiles.__init__
    monkeypatch.setattr(ModalProfiles, "__init__", lambda self, store=None, verifier_=None, probe_=None, environ=None: original(self, store, verifier, probe, {}))
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        client.profiles = profiles
        yield client
    set_default_store(None)


def body(name="work", token_id=ID, token_secret=SECRET, **extra):
    return {"name": name, "token_id": token_id, "token_secret": token_secret, **extra}


def assert_no_secret(response):
    assert response.headers["cache-control"] == "no-store"
    assert not any(secret in response.text for secret in EVERY_SECRET)


def test_every_route_requires_basic_auth_and_changes_nothing_without_it(client):
    client.auth = None
    for response in (
        client.get(URL), client.post(URL, json=body()), client.put(f"{URL}/work/token", json=body()),
        client.put(f"{URL}/work/default"), client.delete(f"{URL}/work"),
    ):
        assert response.status_code == 401
    assert client.profiles.overview() == {"profiles": [], "default": None}


def test_the_whole_lifecycle_over_http_never_returns_a_token(client, verifier):
    added = client.post(URL, json=body(environment="dev"))
    assert added.status_code == 201 and added.json()["default"] == "work"
    item = added.json()["profiles"][0]
    assert (item["token_secret_hint"], item["environment"], item["source"]) == ("…b2c3", "dev", "saved")
    assert_no_secret(added)
    assert client.post(URL, json=body("play", OTHER_ID, OTHER_SECRET)).status_code == 201
    replaced = client.put(f"{URL}/play/token", json={"token_id": THIRD_ID, "token_secret": THIRD_SECRET})
    assert replaced.status_code == 200 and replaced.json()["profiles"][1]["token_secret_hint"] == "…p4o3"
    assert_no_secret(replaced)
    chosen = client.put(f"{URL}/play/default")
    assert chosen.json()["default"] == "play"
    assert_no_secret(chosen)
    listing = client.get(URL)
    assert [p["name"] for p in listing.json()["profiles"]] == ["work", "play"]
    assert_no_secret(listing)
    removed = client.delete(f"{URL}/work")
    assert removed.status_code == 200 and [p["name"] for p in removed.json()["profiles"]] == ["play"]
    assert_no_secret(removed)
    assert verifier.calls == [(ID, SECRET), (OTHER_ID, OTHER_SECRET), (THIRD_ID, THIRD_SECRET)]


def test_the_generic_host_configuration_routes_are_unaffected(client):
    assert client.put("/api/host-config/git_name", json={"value": "Ada"}).status_code == 200
    assert set(client.get("/api/host-config").json()) == {"settings", "credentials"}


@pytest.mark.parametrize("outcome, status", [
    (Rejected("Modal rejected this token ID and secret."), 422),
    (Unavailable("Modal could not be reached, so these credentials were not checked. Try again."), 503),
    (RuntimeError(f"boom {SECRET} {ID}"), 503),
])
def test_a_failed_verification_stores_nothing_and_reveals_nothing(client, verifier, outcome, status, caplog):
    caplog.set_level(logging.DEBUG)
    verifier.outcome = outcome
    response = client.post(URL, json=body())
    assert response.status_code == status
    assert_no_secret(response)
    assert client.get(URL).json()["profiles"] == []
    assert not any(secret in caplog.text for secret in EVERY_SECRET)


def test_conflicts_and_unknown_names_use_their_own_statuses(client):
    client.post(URL, json=body())
    client.post(URL, json=body("play", OTHER_ID, OTHER_SECRET))
    duplicate = client.post(URL, json=body("work", THIRD_ID, THIRD_SECRET))
    default_removal = client.delete(f"{URL}/work")
    assert (duplicate.status_code, default_removal.status_code) == (409, 409)
    for response in (duplicate, default_removal):
        assert_no_secret(response)
    assert client.put(f"{URL}/ghost/token", json=body()).status_code == 404
    assert client.put(f"{URL}/ghost/default").status_code == 404
    assert client.delete(f"{URL}/ghost").status_code == 404
    assert client.profiles.entries()[0].token_secret == SECRET


def test_a_blocked_removal_is_a_conflict_that_names_the_user(client, probe):
    client.post(URL, json=body())
    client.post(URL, json=body("play", OTHER_ID, OTHER_SECRET))
    client.profiles.store.save_app(workspace("a1", profile="play", title="Checkout"))
    response = client.delete(f"{URL}/play")
    assert response.status_code == 409 and "Builder Workspace" in response.json()["detail"]
    assert "play" in [p["name"] for p in client.get(URL).json()["profiles"]]


@pytest.mark.parametrize("payload", [
    {"name": 7, "token_id": ID, "token_secret": SECRET}, {"name": "work", "token_id": ID, "token_secret": ["x", SECRET]},
    {"name": "work", "token_id": ID}, {"name": "bad name", "token_id": ID, "token_secret": SECRET},
    {"name": "work", "token_id": ID, "token_secret": SECRET, "environment": {"x": SECRET}},
    {"name": "work", "token_id": "a" * 9000, "token_secret": SECRET},
])
def test_a_malformed_body_is_refused_without_echoing_what_was_sent(client, verifier, payload):
    response = client.post(URL, json=payload)
    assert response.status_code == 422
    assert_no_secret(response)
    assert verifier.calls == [] and client.get(URL).json()["profiles"] == []


def test_invalid_json_carrying_a_token_is_not_echoed(client):
    response = client.post(URL, content='{"token_secret": "' + SECRET + '", ', headers={"content-type": "application/json"})
    assert response.status_code == 422 and SECRET not in response.text
