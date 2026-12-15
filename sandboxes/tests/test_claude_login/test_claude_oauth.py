"""Claude OAuth helpers: the PKCE pair, code parsing, the token exchange with its CLI verification, and refresh."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from claude_support import ACCESS, EMAIL, REFRESH
from sandbox.claude_login import _oauth


def test_pkce_url_and_code_parsing():
    url, verifier, state = _oauth.start_pkce()
    assert url.startswith("https://claude.com/cai/oauth/authorize?")
    assert "code=true" in url
    assert "code_challenge_method=S256" in url
    assert f"state={state}" in url
    assert verifier
    assert _oauth.parse_submitted_code(f"auth-code#{state}", state) == "auth-code"
    assert _oauth.parse_submitted_code(
        f"https://platform.claude.com/oauth/code/callback?code=cb-code&state={state}",
        state,
    ) == "cb-code"
    with pytest.raises(ValueError, match="state"):
        _oauth.parse_submitted_code("raw-code-only", state)
    with pytest.raises(ValueError, match="state"):
        _oauth.parse_submitted_code("auth-code#wrong-state", state)
    with pytest.raises(ValueError, match="Paste"):
        _oauth.parse_submitted_code("   ", state)


def test_exchange_builds_both_blobs_and_passes_the_claude_status_check(token_endpoint):
    credentials, config, meta = _oauth.exchange_code("the-code", "the-state", "the-verifier")
    claude_oauth = json.loads(credentials)["claudeAiOauth"]
    assert claude_oauth["accessToken"] == ACCESS
    assert claude_oauth["refreshToken"] == REFRESH
    assert json.loads(config)["oauthAccount"]["emailAddress"] == EMAIL
    assert json.loads(config)["hasCompletedOnboarding"] is True
    assert meta == {"account": EMAIL}
    body = token_endpoint.requests[0]["body"]
    assert body["grant_type"] == "authorization_code"
    assert body["code_verifier"] == "the-verifier"


def test_exchange_refuses_credentials_that_the_claude_status_check_rejects(token_endpoint, fake_claude):
    fake_claude(verifies=False)
    with pytest.raises(ValueError, match="could not be verified"):
        _oauth.exchange_code("the-code", "the-state", "the-verifier")


def test_a_rejected_exchange_gives_a_fixed_message(token_endpoint):
    token_endpoint.accepts = False
    with pytest.raises(ValueError, match="OAuth request failed"):
        _oauth.exchange_code("the-code", "the-state", "the-verifier")


def test_refresh_credentials_updates_tokens_and_preserves_metadata(monkeypatch):
    monkeypatch.setattr(
        _oauth.httpx,
        "post",
        lambda *a, **kw: SimpleNamespace(
            is_success=True,
            json=lambda: {"access_token": "acc-2", "refresh_token": "ref-2", "expires_in": 3600},
        ),
    )
    old = json.dumps(
        {"claudeAiOauth": {"accessToken": "acc-1", "refreshToken": "ref-1", "subscriptionType": "max"}}
    ).encode()
    refreshed = json.loads(_oauth.refresh_credentials(old))["claudeAiOauth"]
    assert refreshed["accessToken"] == "acc-2"
    assert refreshed["refreshToken"] == "ref-2"
    assert refreshed["subscriptionType"] == "max"
    assert refreshed["expiresAt"] > 0
