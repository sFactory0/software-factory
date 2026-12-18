"""Docker Hub publishing credentials: the device-flow session becomes a saved PAT and a short-lived API token."""

from __future__ import annotations

import base64
import json

import httpx
import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.docker import _auth, _hub_auth
from sandbox.docker._errors import DockerAuthError, DockerUnavailable
from sandbox.host_config import HostConfig


def _jwt(claims: dict) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"header.{payload}."


@pytest.fixture
def config(tmp_path, monkeypatch) -> HostConfig:
    config = HostConfig(store=FactoryStateStore(tmp_path))
    monkeypatch.setattr(_auth, "_store", lambda: config)
    return config


def test_the_device_session_is_exchanged_for_a_hub_pat():
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(method=request.method, url=str(request.url), auth=request.headers.get("Authorization", ""))
        return httpx.Response(201, json={"data": {"token": "dckr_pat_secret"}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert _hub_auth.issue_hub_pat("session-access", client=client) == "dckr_pat_secret"

    assert seen == {"method": "POST", "url": _hub_auth.AUTO_PAT_URL, "auth": "Bearer session-access"}


def test_a_refused_hub_pat_needs_a_new_sign_in():
    transport = httpx.MockTransport(lambda request: httpx.Response(401, json={"message": "unauthorized"}))

    with httpx.Client(transport=transport) as client:
        with pytest.raises(DockerAuthError, match="refused to create a publishing token"):
            _hub_auth.issue_hub_pat("session-access", client=client)


def test_a_hub_pat_failure_is_reported_as_temporarily_unavailable():
    transport = httpx.MockTransport(lambda request: httpx.Response(503))

    with httpx.Client(transport=transport) as client:
        with pytest.raises(DockerUnavailable, match="HTTP 503"):
            _hub_auth.issue_hub_pat("session-access", client=client)


def test_the_hub_api_token_is_created_from_the_pat():
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(url=str(request.url), body=json.loads(request.content))
        return httpx.Response(200, json={"access_token": "hub-api-token"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert _hub_auth.hub_api_token("youngmahesh", "dckr_pat_secret", client=client) == "hub-api-token"

    assert seen == {
        "url": _hub_auth.HUB_TOKEN_URL,
        "body": {"identifier": "youngmahesh", "secret": "dckr_pat_secret"},
    }


def test_ensure_registry_token_generates_and_saves_the_pat_once(config, monkeypatch):
    connection = _auth.DockerConnection(
        "youngmahesh",
        _jwt({"https://hub.docker.com": {"username": "youngmahesh"}}),
        "refresh-token",
        4_000_000_000.0,
    )
    calls: list[object] = []
    monkeypatch.setattr(_auth, "token_source", lambda: (lambda: calls.append("session") or "session-access"))
    monkeypatch.setattr(
        _hub_auth, "issue_hub_pat", lambda access, *, client=None: calls.append(("pat", access)) or "dckr_pat_secret"
    )

    updated = _hub_auth.ensure_registry_token(connection)
    saved = _auth.load_connection()

    assert updated.registry_token == "dckr_pat_secret"
    assert saved.registry_token == "dckr_pat_secret"
    assert "dckr_pat_secret" not in json.dumps(saved.public_view())
    assert _hub_auth.ensure_registry_token(saved) == saved
    assert calls == ["session", ("pat", "session-access")]
