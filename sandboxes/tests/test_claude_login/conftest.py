"""Claude login fixtures: a real Sign-in store in a temporary directory, a controlled clock, and scripted HTTP and CLI.

Every test runs with a refusing token endpoint and a scripted claude CLI, so none can reach the network.
"""

from __future__ import annotations

import os

import pytest

from claude_support import Clock, ProfileEndpoint, TokenEndpoint, write_fake_claude
from sandbox.claude_login import _oauth
from sandbox.sign_ins import SignIns


@pytest.fixture(autouse=True)
def default_oauth_endpoints(monkeypatch):
    """The tests call the default Anthropic endpoints; an operator's override must not change that."""
    monkeypatch.delenv("CLAUDE_CODE_CUSTOM_OAUTH_URL", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_CLIENT_ID", raising=False)


@pytest.fixture(autouse=True)
def no_unscripted_token_requests(monkeypatch):
    """A test that reaches the token endpoint without scripting it fails here, never on the network."""
    unscripted: list[str] = []

    def refuse(url, **kwargs):
        unscripted.append(url)
        raise AssertionError("Unit test attempted an unscripted token request")

    monkeypatch.setattr(_oauth.httpx, "post", refuse)
    yield
    assert unscripted == [], "a test reached the token endpoint without the token_endpoint fixture"


@pytest.fixture(autouse=True)
def no_unscripted_profile_requests(monkeypatch):
    """A test that reads the profile without scripting it fails here, never on the network."""
    unscripted: list[str] = []

    def refuse(url, **kwargs):
        unscripted.append(url)
        raise AssertionError("Unit test attempted an unscripted profile request")

    monkeypatch.setattr(_oauth.httpx, "get", refuse)
    yield
    assert unscripted == [], "a test read the profile without the profile_endpoint fixture"


@pytest.fixture(autouse=True)
def fake_claude(tmp_path, monkeypatch):
    """Every test puts a scripted claude CLI first on PATH, so no test can run the real one.

    Returns a function that rewrites the script, e.g. ``fake_claude(verifies=False)``.
    """
    bin_dir = tmp_path / "claude-bin"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    write_fake_claude(bin_dir)
    return lambda **options: write_fake_claude(bin_dir, **options)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def signs(tmp_path, clock) -> SignIns:
    return SignIns(str(tmp_path / "factory.db"), clock=clock)


@pytest.fixture
def profile_endpoint(monkeypatch) -> ProfileEndpoint:
    """The scripted Anthropic profile endpoint, the only HTTP GET the OAuth helper can make."""
    endpoint = ProfileEndpoint()
    monkeypatch.setattr(_oauth.httpx, "get", endpoint.get)
    return endpoint


@pytest.fixture
def token_endpoint(monkeypatch, profile_endpoint) -> TokenEndpoint:
    """The scripted Anthropic token endpoint, installed as the only HTTP POST the OAuth helper can make.

    A login also reads the profile that names its account, so this fixture scripts that endpoint too.
    """
    endpoint = TokenEndpoint()
    monkeypatch.setattr(_oauth.httpx, "post", endpoint.post)
    return endpoint


@pytest.fixture
def claude_card(signs):
    """A Claude Provider Account with its first, unsigned Sign-in. Returns (account id, Sign-in id)."""
    account = signs.create_account("claude", "Personal")
    return account["id"], account["sign_ins"][0]["id"]
