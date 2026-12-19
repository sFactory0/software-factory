"""Authenticated Modal browser-login routes: start, poll, cancel, and never return a token."""

import time

import pytest
from fastapi.testclient import TestClient

from modal_profile_support import (
    EVERY_SECRET,
    FakeLoginFlow,
    ID,
    OTHER_ID,
    OTHER_SECRET,
    SECRET,
)
from sandbox.apps._store import set_default_store
from sandbox.host_config import ModalProfiles, _modal_login
from sandbox.host_config._modal_login import ModalLogins, Token
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


URL = "/api/host-config/modal-profiles"


@pytest.fixture
def client(profiles, monkeypatch, verifier, probe):
    set_default_store(profiles.store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    original = ModalProfiles.__init__
    monkeypatch.setattr(
        ModalProfiles,
        "__init__",
        lambda self, store=None, verifier_=None, probe_=None, environ=None: original(
            self, store, verifier, probe, {}
        ),
    )
    flow = FakeLoginFlow(Token(OTHER_ID, OTHER_SECRET, "acme"))
    monkeypatch.setattr(_modal_login, "LOGINS", ModalLogins(flow))
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        client.profiles = profiles
        client.flow = flow
        yield client
    set_default_store(None)


def assert_no_secret(response):
    assert response.headers["cache-control"] == "no-store"
    assert not any(secret in response.text for secret in EVERY_SECRET)


def wait_for(client, attempt_id, status, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"{URL}/login/{attempt_id}")
        assert response.status_code == 200
        if response.json()["status"] == status:
            return response
        time.sleep(0.01)
    raise AssertionError(f"The attempt never reached {status!r}.")


def test_every_login_route_requires_basic_auth(client):
    client.auth = None
    for response in (
        client.post(f"{URL}/login", json={"name": "work", "mode": "add"}),
        client.get(f"{URL}/login/missing"),
        client.post(f"{URL}/login/missing/cancel"),
    ):
        assert response.status_code == 401


def test_the_browser_login_lifecycle_never_returns_a_token(client):
    started = client.post(
        f"{URL}/login", json={"name": " work ", "environment": " dev ", "mode": "add"}
    )
    assert started.status_code == 201
    view = started.json()
    assert (view["name"], view["mode"], view["status"], view["url"]) == (
        "work",
        "add",
        "waiting",
        FakeLoginFlow.URL,
    )
    assert_no_secret(started)

    client.flow.release.set()
    finished = wait_for(client, view["id"], "success")
    assert finished.json()["workspace"] == "acme"
    assert_no_secret(finished)

    listing = client.get(URL)
    assert listing.json()["profiles"][0]["name"] == "work"
    assert listing.json()["profiles"][0]["environment"] == "dev"
    assert_no_secret(listing)


def test_reconnect_is_a_replace_attempt_and_the_previous_token_survives_a_failure(
    client,
):
    assert (
        client.post(
            URL, json={"name": "work", "token_id": ID, "token_secret": SECRET}
        ).status_code
        == 201
    )
    started = client.post(f"{URL}/login", json={"name": "work", "mode": "replace"})
    assert started.status_code == 201 and started.json()["mode"] == "replace"

    # The old pair is still stored while the attempt waits.
    assert (
        client.profiles.entries()[0].token_id,
        client.profiles.entries()[0].token_secret,
    ) == (ID, SECRET)
    client.flow.release.set()
    finished = wait_for(client, started.json()["id"], "success")
    assert_no_secret(finished)
    assert client.profiles.entries()[0].token_id == OTHER_ID


@pytest.mark.parametrize(
    "payload, status",
    [
        ({"name": "work", "mode": "delete"}, 422),
        ({"name": None, "mode": "add"}, 422),
        ({"name": "bad name", "mode": "add"}, 422),
        ({"name": "work", "mode": "add"}, 409),
        ({"name": "ghost", "mode": "replace"}, 404),
    ],
)
def test_invalid_or_unavailable_targets_are_refused_before_a_flow_starts(
    client, payload, status
):
    client.post(URL, json={"name": "work", "token_id": ID, "token_secret": SECRET})
    flow_calls = list(client.flow.calls)
    response = client.post(f"{URL}/login", json=payload)
    assert response.status_code == status
    assert_no_secret(response)
    assert client.flow.calls == flow_calls


def test_a_failed_flow_start_is_reported_and_stores_nothing(client):
    client.flow.error = RuntimeError(f"boom {SECRET}")
    response = client.post(f"{URL}/login", json={"name": "work", "mode": "add"})
    assert response.status_code == 503
    assert_no_secret(response)
    assert client.get(URL).json()["profiles"] == []


def test_cancel_keeps_the_previous_credentials_and_unknown_ids_are_404(client):
    assert (
        client.post(
            URL, json={"name": "work", "token_id": ID, "token_secret": SECRET}
        ).status_code
        == 201
    )
    started = client.post(f"{URL}/login", json={"name": "work", "mode": "replace"})
    attempt_id = started.json()["id"]

    cancelled = client.post(f"{URL}/login/{attempt_id}/cancel")
    assert cancelled.status_code == 200
    assert (cancelled.json()["status"], cancelled.json()["error"]) == (
        "cancelled",
        "Modal sign-in cancelled.",
    )
    assert_no_secret(cancelled)

    assert client.get(f"{URL}/login/{attempt_id}").json()["status"] == "cancelled"
    assert client.get(f"{URL}/login/missing").status_code == 404
    assert client.post(f"{URL}/login/missing/cancel").status_code == 404
    assert client.profiles.entries()[0].token_id == ID


def test_a_malformed_body_is_refused_without_echoing_it(client):
    response = client.post(
        f"{URL}/login",
        content='{"name": "' + SECRET + '", ',
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422 and SECRET not in response.text
