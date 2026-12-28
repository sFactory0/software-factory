"""Claude login over the Sign-in routes: the PKCE URL, the pasted code and cancel, with no secret in any response."""

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import sandbox.claude_login as claude_login
from claude_support import ACCESS, REFRESH
from sandbox.claude_login import FLOW
from sandbox.sign_ins import create_router
from sandbox.sign_ins._flows import flow_for

pytestmark = pytest.mark.slow_sandbox

LOGIN = "/api/sign-in-accounts/sign-ins/{}/login"


@pytest.fixture
def client(signs):
    app = FastAPI()
    app.include_router(create_router(signs))  # the default registry: the package's own FLOW
    return TestClient(app)


def _state(url: str) -> str:
    return parse_qs(urlsplit(url).query)["state"][0]


def test_begin_returns_202_with_the_authorization_url_and_never_the_verifier(client, signs, claude_card):
    _, sign_in_id = claude_card
    response = client.post(LOGIN.format(sign_in_id))
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "pending"
    assert body["authorization_url"].startswith("https://claude.com/cai/oauth/authorize?")
    assert signs.login_secret(sign_in_id, body["id"])["verifier"] not in response.text


def test_a_repeated_begin_and_a_poll_return_the_same_attempt(client, claude_card):
    _, sign_in_id = claude_card
    first = client.post(LOGIN.format(sign_in_id)).json()
    again = client.post(LOGIN.format(sign_in_id)).json()
    assert again["id"] == first["id"]
    assert client.get(LOGIN.format(sign_in_id)).json()["attempt"]["id"] == first["id"]


def test_a_wrong_state_is_a_400_and_the_attempt_keeps_waiting(client, claude_card):
    _, sign_in_id = claude_card
    client.post(LOGIN.format(sign_in_id))
    response = client.post(f"{LOGIN.format(sign_in_id)}/code", json={"code": "code#wrong-state"})
    assert response.status_code == 400
    assert client.get(LOGIN.format(sign_in_id)).json()["attempt"]["status"] == "pending"


def test_a_valid_code_publishes_and_no_response_carries_a_credential(client, signs, claude_card, token_endpoint):
    _, sign_in_id = claude_card
    begun = client.post(LOGIN.format(sign_in_id))
    state = _state(begun.json()["authorization_url"])
    verifier = signs.login_secret(sign_in_id, begun.json()["id"])["verifier"]
    completed = client.post(f"{LOGIN.format(sign_in_id)}/code", json={"code": f"route-code#{state}"})
    assert completed.status_code == 200
    assert completed.json()["attempt"]["status"] == "success"
    polled = client.get(LOGIN.format(sign_in_id))
    accounts = client.get("/api/sign-in-accounts", params={"provider": "claude"})
    assert accounts.json()["accounts"][0]["identity"] == "alice@example.test"
    for response in (begun, completed, polled, accounts):
        for secret in (ACCESS, REFRESH, verifier, "claudeAiOauth", "oauthAccount"):
            assert secret not in response.text


def test_cancel_ends_the_attempt(client, claude_card):
    _, sign_in_id = claude_card
    client.post(LOGIN.format(sign_in_id))
    cancelled = client.delete(LOGIN.format(sign_in_id))
    assert cancelled.status_code == 200
    assert cancelled.json()["attempt"]["status"] == "cancelled"


def test_the_retired_claude_admin_routes_are_gone(client, claude_card):
    assert client.post("/api/claude-admin/A/login", json={}).status_code == 404
    assert client.get("/api/claude-admin").status_code == 404


def test_the_registry_resolves_the_package_flow():
    assert flow_for("claude") is claude_login.FLOW is FLOW
    assert FLOW.provider == "claude"


def test_the_claude_login_package_has_no_profile_pool_dependency_or_old_routes():
    package = Path(claude_login.__file__).parent
    for source in package.glob("*.py"):
        assert "profile_pool" not in source.read_text(encoding="utf-8"), source.name
    assert not (package / "_routes.py").exists()
    assert not (package / "_models.py").exists()
