"""An exclusive Provider Account needs its identity before one of its Sign-ins can be ready (ADR 0214, decision 10).

A shared Provider has no such rule. A live lease may record the identity of a card that has none, once, and refuses
any identity another card holds or a card's own different one. A Claude Check uses that to repair a legacy card.
"""

import sqlite3

import pytest

from sandbox.sign_ins import LeaseLost
from sign_in_support import SYNTHETIC_FILES

pytestmark = pytest.mark.slow_sandbox

EMAIL = "owner@example.test"


def _ready_claude_without_identity(signs) -> tuple[str, str]:
    """A Claude card with a ready Sign-in and no identity, the state a legacy row migrates to.

    Returns (card id, Sign-in id).
    """
    account = signs.create_account("claude", "Personal")
    sign_in_id = account["sign_ins"][0]["id"]
    signs.set_credentials(sign_in_id, SYNTHETIC_FILES["claude"], identity=EMAIL)
    with sqlite3.connect(signs.database.path) as db:
        db.execute("UPDATE provider_accounts SET identity=NULL, identity_label=NULL WHERE id=?", (account["id"],))
    return account["id"], sign_in_id


def _check_lease(signs, sign_in_id: str):
    return signs.lease("claude", consumer_kind="host_refresh", consumer_label="Sign-in check",
                       selection=sign_in_id, ttl_seconds=60)


@pytest.mark.parametrize("provider", ["codex", "claude"])
def test_a_login_that_confirms_no_identity_is_refused_and_the_sign_in_stays_unsigned(signs, provider):
    account = signs.create_account(provider, "Work")
    sign_in_id = account["sign_ins"][0]["id"]
    attempt = signs.begin_login(sign_in_id)
    with pytest.raises(RuntimeError, match="did not confirm"):
        signs.publish_login(sign_in_id, attempt["id"], SYNTHETIC_FILES[provider], None)
    view = signs.account(account["id"])
    assert view["identity"] is None
    assert view["sign_ins"][0]["state"] == "unsigned"
    assert signs.login_attempt(sign_in_id)["status"] == "starting"


@pytest.mark.parametrize("provider", ["codex", "claude"])
def test_a_direct_write_to_an_exclusive_sign_in_needs_an_identity(signs, provider):
    account = signs.create_account(provider, "Work")
    with pytest.raises(RuntimeError, match="did not confirm"):
        signs.set_credentials(account["sign_ins"][0]["id"], SYNTHETIC_FILES[provider])
    assert signs.account(account["id"])["sign_ins"][0]["state"] == "unsigned"


@pytest.mark.parametrize("provider", ["antigravity", "opencode"])
def test_a_shared_sign_in_is_ready_without_an_identity(signs, provider):
    account = signs.create_account(provider, "Shared")
    view = signs.set_credentials(account["sign_ins"][0]["id"], SYNTHETIC_FILES[provider])
    assert view["identity"] is None
    assert view["sign_ins"][0]["state"] == "ready"


def test_a_live_lease_records_the_identity_of_a_card_that_has_none(signs):
    card_id, sign_in_id = _ready_claude_without_identity(signs)
    lease = _check_lease(signs, sign_in_id)
    lease.confirm_identity(EMAIL, "email")
    assert lease.identity == EMAIL
    lease.release()
    view = signs.account(card_id)
    assert view["identity"] == EMAIL
    assert view["identity_label"] == "email"
    assert view["sign_ins"][0]["state"] == "ready"


def test_a_lease_refuses_an_identity_that_another_card_holds(signs):
    card_id, sign_in_id = _ready_claude_without_identity(signs)
    other = signs.create_account("claude", "Other")
    signs.set_credentials(other["sign_ins"][0]["id"], SYNTHETIC_FILES["claude"], identity=EMAIL)
    lease = _check_lease(signs, sign_in_id)
    with pytest.raises(RuntimeError, match="already added"):
        lease.confirm_identity(EMAIL, "email")
    lease.release()
    assert signs.account(card_id)["identity"] is None


def test_a_lease_does_not_change_the_identity_of_a_card_that_has_one(signs):
    account = signs.create_account("claude", "Personal")
    sign_in_id = account["sign_ins"][0]["id"]
    signs.set_credentials(sign_in_id, SYNTHETIC_FILES["claude"], identity=EMAIL)
    lease = _check_lease(signs, sign_in_id)
    with pytest.raises(RuntimeError, match="different account"):
        lease.confirm_identity("stranger@example.test", "email")
    lease.release()
    assert signs.account(account["id"])["identity"] == EMAIL


def test_an_expired_lease_cannot_record_an_identity(signs, clock):
    card_id, sign_in_id = _ready_claude_without_identity(signs)
    lease = _check_lease(signs, sign_in_id)
    clock.advance(61)
    with pytest.raises(LeaseLost):
        lease.confirm_identity(EMAIL, "email")
    assert signs.account(card_id)["identity"] is None
