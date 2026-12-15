"""Isolated host state; nothing here reaches the network."""

import pytest

from opencode_support import KEY, FakeUsage
from sandbox.sign_ins import SignIns


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("OPENCODE_GO_API_KEY", raising=False)
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)


@pytest.fixture
def signs(tmp_path) -> SignIns:
    return SignIns(str(tmp_path / "factory.db"))


@pytest.fixture
def usage() -> FakeUsage:
    return FakeUsage()


@pytest.fixture
def card(signs) -> str:
    """A ready OpenCode card holding KEY, written directly the way a verified key is. Returns the Sign-in id."""
    account = signs.create_account("opencode", "OpenCode")
    sign_in_id = account["sign_ins"][0]["id"]
    signs.set_credentials(sign_in_id, {"key": KEY.encode("utf-8")}, account_hint=KEY[-4:])
    return sign_in_id
