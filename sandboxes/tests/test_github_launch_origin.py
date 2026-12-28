"""A launch capability names the Factory API origin, never the App Base Domain apex (ADR 0200, ADR 0202).

The apex is the Vercel-hosted dashboard behind Basic auth. A sandbox that posts its capability there
receives 401 before the token service runs, so Git and `gh` fail with a login error.
"""

from __future__ import annotations

import pytest

from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.github_app import _launch
from sandbox.github_app._client import GitHubAppError, RUNTIME_PERMISSIONS
from sandbox.github_app._connection_store import GitHubConnectionStore
from sandbox.github_app._store import GitHubLaunchStore

pytestmark = pytest.mark.slow_sandbox

TOKEN_PATH = "/api/device-access/github-token"


@pytest.fixture
def backend(monkeypatch, tmp_path):
    """The Factory Backend issuing a launch: backend-local, App configured, no explicit origin."""
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    for name in ("FACTORY_LOCAL_FACTORY", "FACTORY_PUBLIC_URL", "FACTORY_HOST_API_ORIGIN", "HOST_API_ORIGIN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(_launch, "credentials", lambda: object())
    store = FactoryStateStore(tmp_path)
    set_default_store(store)
    GitHubConnectionStore(store.database).save_connection(
        organization="example-org", app_id="1", app_slug="app", installation_id="2",
        repository_selection="selected", permissions=dict(RUNTIME_PERMISSIONS), repositories_count=1,
    )
    try:
        yield GitHubLaunchStore(store.database)
    finally:
        set_default_store(None)


def _token_url(store: GitHubLaunchStore) -> str:
    env = _launch.issue_for_launch("example-org/app", "sandbox", store=store)
    return env["FACTORY_GITHUB_TOKEN_URL"]


def test_the_token_url_is_the_factory_api_origin_not_the_dashboard_apex(backend, monkeypatch):
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")
    assert _token_url(backend) == f"https://api.apps.example.com{TOKEN_PATH}"


def test_a_stale_endpoint_variable_cannot_send_the_token_request_to_the_apex(backend, monkeypatch):
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")
    monkeypatch.setenv("MODAL_SANDBOX_ENDPOINT_URL", "https://apps.example.com")
    assert _token_url(backend) == f"https://api.apps.example.com{TOKEN_PATH}"


def test_an_explicit_public_tunnel_is_the_token_origin(backend, monkeypatch):
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")
    monkeypatch.setenv("FACTORY_PUBLIC_URL", "https://factory.tunnel.example")
    assert _token_url(backend) == f"https://factory.tunnel.example{TOKEN_PATH}"


def test_no_factory_origin_fails_closed_before_any_capability_is_recorded(backend):
    with pytest.raises(GitHubAppError, match="FACTORY_PUBLIC_URL or APPS_BASE_DOMAIN"):
        _launch.issue_for_launch("example-org/app", "sandbox", store=backend)
    assert backend.for_sandbox("sandbox") == []


def test_remote_launch_credentials_propagate_safe_refusal_detail(monkeypatch):
    import httpx

    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    monkeypatch.setattr(_launch, "credentials", lambda: object())
    detail = "The GitHub App installation is missing required permissions: Actions (write)."

    class FakeResponse:
        status_code = 409

        def json(self):
            return {"detail": detail}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(httpx, "Client", FakeClient)
    with pytest.raises(GitHubAppError, match=r"Actions \(write\)") as caught:
        _launch.issue_for_launch(
            "example-org/app", "sandbox", origin="https://factory.example.com",
            config={"WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"},
        )
    assert caught.value.status == 409
