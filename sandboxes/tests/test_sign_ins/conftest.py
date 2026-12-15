"""Sign-in store fixtures: a real SQLite file in a temporary directory and a controlled clock."""

import pytest

from sandbox.sign_ins import SignIns
from sign_in_support import SYNTHETIC_FILES, Clock


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def signs(tmp_path, clock) -> SignIns:
    return SignIns(str(tmp_path / "factory.db"), clock=clock)


@pytest.fixture
def add_signed_in(signs):
    """Create a card and complete its first login. Returns (account view, sign-in id)."""

    def make(provider: str = "codex", *, identity: str | None = "user@example.test", name: str = "Work"):
        account = signs.create_account(provider, name)
        sign_in_id = account["sign_ins"][0]["id"]
        attempt = signs.begin_login(sign_in_id)
        signs.publish_login(sign_in_id, attempt["id"], SYNTHETIC_FILES[provider], identity, identity)
        return signs.account(account["id"]), sign_in_id

    return make


@pytest.fixture
def add_sign_in_signed(signs):
    """Add a further exclusive Sign-in to a card and complete its own login. Returns the new sign-in id."""

    def make(account_id: str, provider: str = "codex", identity: str | None = "user@example.test"):
        view = signs.add_sign_in(account_id)
        sign_in_id = view["sign_ins"][-1]["id"]
        attempt = signs.begin_login(sign_in_id)
        signs.publish_login(sign_in_id, attempt["id"], SYNTHETIC_FILES[provider], identity, identity)
        return sign_in_id

    return make
