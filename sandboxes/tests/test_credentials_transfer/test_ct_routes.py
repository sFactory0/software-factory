"""The routes: the dashboard login typed again, the throttle, size limits, no-store, and no secret in any answer or log."""

import json
import logging

import pytest
from fastapi.testclient import TestClient

from ct_support import EVERY_SECRET, GITHUB, LOGIN, PASSPHRASE, REAL_CRYPTO
from sandbox import credentials_transfer
from sandbox.apps._store import set_default_store
from sandbox.credentials_transfer import LOGIN_GATE
from sandbox.credentials_transfer import _routes
from sandbox.web import create_app

URL = "/api/credentials-transfer"


@pytest.fixture
def client(source, monkeypatch):
    set_default_store(source.store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", LOGIN)
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    # The routes build the service from the default store; give it this host's fakes.
    monkeypatch.setattr(_routes, "CredentialsTransfer", lambda: source.transfer())
    with TestClient(create_app()) as client:
        client.auth = ("operator", LOGIN)
        yield client
    set_default_store(None)


@pytest.fixture
def client_real(client, source, monkeypatch):
    monkeypatch.setattr(_routes, "CredentialsTransfer", lambda: source.transfer(REAL_CRYPTO))
    return client


def export(client, **body):
    return client.post(f"{URL}/export", json={"login_password": LOGIN, "passphrase": PASSPHRASE, **body})


def test_every_route_requires_basic_auth(client):
    client.auth = None
    assert export(client).status_code == 401
    assert client.post(f"{URL}/import", json={}).status_code == 401


def test_export_returns_an_encrypted_no_store_download_with_no_secret(client_real):
    client = client_real
    response = export(client)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "attachment" in response.headers["content-disposition"] and ".age" in response.headers["content-disposition"]
    assert response.text.startswith("-----BEGIN AGE ENCRYPTED FILE-----")
    for secret in EVERY_SECRET + (PASSPHRASE, LOGIN):
        assert secret not in response.text


def test_the_dashboard_password_must_be_typed_again_on_both_routes(client):
    for wrong in (None, "", "wrong", LOGIN + " ", 5):
        response = export(client, login_password=wrong)
        assert response.status_code == 403 and response.headers["cache-control"] == "no-store"
        assert LOGIN not in response.text
        LOGIN_GATE.reset()
    file = export(client).text
    LOGIN_GATE.reset()
    response = client.post(f"{URL}/import", json={"login_password": "wrong", "passphrase": PASSPHRASE, "file": file})
    assert response.status_code == 403


def test_wrong_passwords_are_throttled_and_a_lockout_does_not_reveal_the_right_one(client):
    for _ in range(5):
        assert export(client, login_password="guess").status_code == 403
    for password in ("guess", LOGIN):
        locked = export(client, login_password=password)
        assert locked.status_code == 429 and int(locked.headers["retry-after"]) > 0
        assert locked.json() == export(client, login_password="guess").json()
    LOGIN_GATE.reset()
    assert export(client).status_code == 200


def test_no_dashboard_password_configured_means_no_transfer(client, monkeypatch):
    monkeypatch.setattr(LOGIN_GATE, "_expected", lambda: None)
    assert export(client, login_password="").status_code == 503


def test_passphrase_rules_and_failures_are_fixed_text(client_real, shared_export):
    client = client_real
    short = export(client, passphrase="short")
    assert short.status_code == 422 and "at least 12" in short.json()["detail"]
    assert export(client, passphrase=None).status_code == 422
    file = shared_export.decode("ascii")
    wrong = client.post(f"{URL}/import", json={"login_password": LOGIN, "passphrase": "x" * 12 + "wrong", "file": file})
    damaged = client.post(f"{URL}/import", json={"login_password": LOGIN, "passphrase": PASSPHRASE, "file": file[:-70]})
    assert wrong.status_code == damaged.status_code == 422 and wrong.json() == damaged.json()
    plain = client.post(f"{URL}/import", json={"login_password": LOGIN, "passphrase": PASSPHRASE, "file": '{"a": 1}'})
    assert plain.status_code == 422 and plain.json() != wrong.json()


def test_import_reports_each_item_and_leaks_nothing(client_real, target, source, monkeypatch):
    client = client_real
    file = export(client).text
    monkeypatch.setattr(_routes, "CredentialsTransfer", lambda: target.transfer(REAL_CRYPTO))
    response = client.post(f"{URL}/import", json={"login_password": LOGIN, "passphrase": PASSPHRASE, "file": file})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = response.json()
    assert {row["outcome"] for row in body["items"]} == {"added"} and body["warnings"]
    for secret in EVERY_SECRET + (PASSPHRASE, LOGIN):
        assert secret not in response.text
    assert target.config.resolve("github_token_test") == GITHUB


def test_a_missing_file_and_a_malformed_body_are_refused(client):
    assert client.post(f"{URL}/import", json={"login_password": LOGIN, "passphrase": PASSPHRASE}).status_code == 400
    bad = client.post(f"{URL}/export", content=b"{not json", headers={"content-type": "application/json"})
    assert bad.status_code == 400 and "not json" not in bad.text
    assert client.post(f"{URL}/export", json=["a list"]).status_code == 400
    # A malformed body is never echoed back, unlike FastAPI's own validation errors.
    assert PASSPHRASE not in client.post(f"{URL}/export", json={"passphrase": [PASSPHRASE]}).text


def test_an_oversized_upload_is_refused_before_it_is_read(client, monkeypatch):
    huge = {"login_password": LOGIN, "passphrase": PASSPHRASE, "file": "A" * (_routes.MAX_REQUEST_BYTES + 10)}
    response = client.post(f"{URL}/import", json=huge)
    assert response.status_code == 413
    # Even a request that does not declare its length is stopped once it passes the limit.
    chunks = (b"x" * 100_000 for _ in range(20))
    assert client.post(f"{URL}/import", content=chunks, headers={"content-type": "application/json"}).status_code == 413


def test_nothing_secret_reaches_the_log(client, caplog):
    caplog.set_level(logging.DEBUG)
    export(client, login_password="wrong")
    file = export(client).text
    wrong = client.post(f"{URL}/import", json={"login_password": LOGIN, "passphrase": "nope-nope-nope", "file": file})
    assert wrong.status_code == 422
    imported = client.post(f"{URL}/import", json={"login_password": LOGIN, "passphrase": PASSPHRASE, "file": file})
    assert imported.status_code == 200
    for secret in EVERY_SECRET + (PASSPHRASE, "nope-nope-nope", LOGIN, "wrong"):
        assert secret not in caplog.text


def test_an_unexpected_failure_answers_with_fixed_text(client, monkeypatch):
    def boom():
        raise RuntimeError(f"leaked {GITHUB} {PASSPHRASE}")

    monkeypatch.setattr(_routes, "CredentialsTransfer", boom)
    response = export(client)
    assert response.status_code == 503 and GITHUB not in response.text and PASSPHRASE not in response.text


def test_one_transfer_runs_at_a_time(client):
    assert _routes._BUSY.acquire(blocking=False)
    try:
        assert export(client).status_code == 429
    finally:
        _routes._BUSY.release()
    assert export(client).status_code == 200
