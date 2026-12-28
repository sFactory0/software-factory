"""Codex login over the Sign-in routes: the API drives the flow, and no response carries a token or an auth file."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import sandbox.codex_login as codex_login
from codex_support import SYNTHETIC_ACCESS, SYNTHETIC_REFRESH, auth_file
from sandbox.codex_login._flow import CodexFlow
from sandbox.sign_ins import create_router
from sandbox.sign_ins._flows import flow_for

pytestmark = pytest.mark.slow_sandbox

LOGIN = "/api/sign-in-accounts/sign-ins/{}/login"


@pytest.fixture
def client(signs, recorder):
    flow = CodexFlow(start=recorder)  # one flow for the app, so its one-worker-per-attempt rule holds across requests
    app = FastAPI()
    app.include_router(create_router(signs, flow_for=lambda provider: flow))
    return TestClient(app)


def _no_token_in(*responses) -> None:
    for response in responses:
        text = response.text
        assert SYNTHETIC_ACCESS not in text
        assert SYNTHETIC_REFRESH not in text
        assert '"tokens"' not in text


def test_begin_returns_202_and_a_repeated_begin_returns_the_same_attempt(client, codex_card, recorder):
    _, sign_in_id = codex_card
    first = client.post(LOGIN.format(sign_in_id))
    again = client.post(LOGIN.format(sign_in_id))
    assert first.status_code == again.status_code == 202
    assert again.json()["id"] == first.json()["id"]
    assert len(recorder.calls) == 1
    assert client.get(LOGIN.format(sign_in_id)).json()["attempt"]["id"] == first.json()["id"]


def test_a_completed_login_is_polled_as_success_and_no_response_carries_the_auth_file(client, codex_card, recorder):
    account_id, sign_in_id = codex_card
    begun = client.post(LOGIN.format(sign_in_id))
    recorder.run()  # the worker runs the scripted codex CLI and publishes the verified auth file
    polled = client.get(LOGIN.format(sign_in_id))
    accounts = client.get("/api/sign-in-accounts", params={"provider": "codex"})
    assert polled.json()["attempt"]["status"] == "success"
    assert accounts.json()["accounts"][0]["identity"] == "alice@example.test"
    _no_token_in(begun, polled, accounts)


def test_a_pasted_code_is_refused_for_codex(client, codex_card):
    _, sign_in_id = codex_card
    response = client.post(f"{LOGIN.format(sign_in_id)}/code", json={"code": "anything"})
    assert response.status_code == 400


def test_cancel_ends_the_attempt_and_a_new_begin_starts_another(client, codex_card, recorder):
    _, sign_in_id = codex_card
    first = client.post(LOGIN.format(sign_in_id)).json()
    cancelled = client.delete(LOGIN.format(sign_in_id))
    assert cancelled.json()["attempt"]["status"] == "cancelled"
    second = client.post(LOGIN.format(sign_in_id)).json()
    assert second["id"] != first["id"]
    assert len(recorder.calls) == 2


def test_begin_is_refused_with_409_while_the_sign_in_is_leased(client, signs, codex_card):
    _, sign_in_id = codex_card
    signs.set_credentials(sign_in_id, {"auth.json": auth_file()}, identity="ops@example.test")
    lease = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sandbox-a",
                        selection=sign_in_id, ttl_seconds=600)
    response = client.post(LOGIN.format(sign_in_id))
    assert response.status_code == 409
    assert "currently in use" in response.json()["detail"]
    lease.release()


def test_unknown_sign_ins_are_404(client):
    assert client.post(LOGIN.format("missing")).status_code == 404
    assert client.get(LOGIN.format("missing")).status_code == 404


def test_the_retired_codex_admin_routes_are_gone(client, codex_card):
    assert client.post("/api/codex-admin/A/login", json={}).status_code == 404
    assert client.get("/api/codex-admin").status_code == 404


def test_the_registry_resolves_the_package_flow():
    assert flow_for("codex") is codex_login.FLOW
    assert codex_login.FLOW.provider == "codex"


def test_the_codex_login_package_has_no_profile_pool_dependency_or_old_routes():
    package = Path(codex_login.__file__).parent
    for source in package.glob("*.py"):
        assert "profile_pool" not in source.read_text(encoding="utf-8"), source.name
    assert not (package / "_routes.py").exists()
    assert not (package / "_models.py").exists()
