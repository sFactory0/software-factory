"""Claude login flow against a real Sign-in store: PKCE attempts, pasted codes, verified publishing, cancel, expiry."""

import json
import sqlite3
from urllib.parse import parse_qs, urlsplit

import pytest

from claude_support import ACCESS, EMAIL, REFRESH, claude_blobs, profile_reply, stored_files
from sandbox.claude_login import FLOW as flow
from sandbox.claude_login._flow import claude_tokens_present
from sandbox.sign_ins import SignIns

pytestmark = pytest.mark.slow_sandbox


FAILED = "Claude sign-in could not complete. Retry the login."
NO_EMAIL = "Claude did not confirm the account email. Retry the login."
CHECK_NO_EMAIL = "Claude did not confirm the account email. Sign in again to record it."


def _state(authorization_url: str) -> str:
    return parse_qs(urlsplit(authorization_url).query)["state"][0]


def _complete_login(signs, sign_in_id: str) -> dict:
    """One whole login: begin, then paste the code with the state the URL carries."""
    attempt = flow.begin(signs, signs.sign_in(sign_in_id))
    code = f"authorization-code#{_state(attempt['authorization_url'])}"
    return flow.submit_code(signs, signs.sign_in(sign_in_id), code)


def _access(signs, sign_in_id: str) -> str:
    return json.loads(stored_files(signs, sign_in_id)[".credentials.json"])["claudeAiOauth"]["accessToken"]


def _ready_without_identity(signs, account_id: str, sign_in_id: str, blobs: dict[str, bytes]) -> None:
    """A ready Sign-in on a card with no identity: the state a legacy Claude row migrates to, with no email on it."""
    signs.set_credentials(sign_in_id, blobs, identity=EMAIL)
    with sqlite3.connect(signs.database.path) as db:
        db.execute("UPDATE provider_accounts SET identity=NULL, identity_label=NULL WHERE id=?", (account_id,))


# Attempts ----------------------------------------------------------------------------------------

def test_begin_opens_a_pending_pkce_attempt_and_keeps_the_verifier_in_the_store(signs, claude_card):
    _, sign_in_id = claude_card
    attempt = flow.begin(signs, signs.sign_in(sign_in_id))
    assert attempt["status"] == "pending"
    assert attempt["authorization_url"].startswith("https://claude.com/cai/oauth/authorize?")
    assert "code_challenge_method=S256" in attempt["authorization_url"]
    secret = signs.login_secret(sign_in_id, attempt["id"])
    assert secret["verifier"]
    assert secret["verifier"] not in json.dumps(attempt)
    assert _state(attempt["authorization_url"]) == secret["state"]


def test_a_repeated_begin_returns_the_same_pending_attempt(signs, claude_card):
    _, sign_in_id = claude_card
    first = flow.begin(signs, signs.sign_in(sign_in_id))
    again = flow.begin(signs, signs.sign_in(sign_in_id))
    assert again["id"] == first["id"]
    assert again["authorization_url"] == first["authorization_url"]


def test_begin_is_refused_while_the_sign_in_is_leased(signs, claude_card):
    _, sign_in_id = claude_card
    signs.set_credentials(sign_in_id, claude_blobs(), identity=EMAIL)
    lease = signs.lease("claude", consumer_kind="modal_sandbox", consumer_label="sandbox-a",
                        selection=sign_in_id, ttl_seconds=600)
    with pytest.raises(RuntimeError, match="currently in use"):
        flow.begin(signs, signs.sign_in(sign_in_id))
    lease.release()


def test_the_pending_attempt_is_still_visible_to_a_new_service_instance(tmp_path, clock, signs, claude_card):
    _, sign_in_id = claude_card
    attempt = flow.begin(signs, signs.sign_in(sign_in_id))
    reopened = SignIns(str(tmp_path / "factory.db"), clock=clock)  # a later request, as after navigation
    shown = flow.poll(reopened, reopened.sign_in(sign_in_id))
    assert shown["id"] == attempt["id"]
    assert shown["authorization_url"] == attempt["authorization_url"]


# Pasted codes ------------------------------------------------------------------------------------

def test_a_wrong_state_is_refused_and_the_attempt_keeps_waiting_for_the_right_code(signs, claude_card, token_endpoint):
    _, sign_in_id = claude_card
    flow.begin(signs, signs.sign_in(sign_in_id))
    with pytest.raises(ValueError, match="state"):
        flow.submit_code(signs, signs.sign_in(sign_in_id), "some-code#not-the-state")
    assert flow.poll(signs, signs.sign_in(sign_in_id))["status"] == "pending"
    assert token_endpoint.requests == []


def test_a_code_with_the_right_state_publishes_ready_credentials_under_the_account_email(signs, claude_card,
                                                                                         token_endpoint):
    account_id, sign_in_id = claude_card
    final = _complete_login(signs, sign_in_id)
    assert final["status"] == "success"
    view = signs.account(account_id)
    assert view["identity"] == EMAIL
    assert view["identity_label"] == "email"
    assert view["sign_ins"][0]["state"] == "ready"
    stored = stored_files(signs, sign_in_id)
    assert json.loads(stored[".credentials.json"])["claudeAiOauth"]["refreshToken"] == REFRESH
    assert json.loads(stored[".claude.json"])["oauthAccount"]["emailAddress"] == EMAIL


def test_the_token_request_carries_the_code_and_the_pkce_verifier(signs, claude_card, token_endpoint):
    _, sign_in_id = claude_card
    attempt = flow.begin(signs, signs.sign_in(sign_in_id))
    secret = signs.login_secret(sign_in_id, attempt["id"])
    flow.submit_code(signs, signs.sign_in(sign_in_id), f"the-code#{secret['state']}")
    body = token_endpoint.requests[0]["body"]
    assert body["code"] == "the-code"
    assert body["code_verifier"] == secret["verifier"]
    assert body["state"] == secret["state"]


def test_a_pasted_callback_url_with_the_right_state_is_accepted(signs, claude_card, token_endpoint):
    _, sign_in_id = claude_card
    attempt = flow.begin(signs, signs.sign_in(sign_in_id))
    state = _state(attempt["authorization_url"])
    callback = f"https://platform.claude.com/oauth/code/callback?code=callback-code&state={state}"
    assert flow.submit_code(signs, signs.sign_in(sign_in_id), callback)["status"] == "success"
    assert token_endpoint.requests[0]["body"]["code"] == "callback-code"


def test_a_code_is_exchanged_at_most_once(signs, claude_card, token_endpoint):
    _, sign_in_id = claude_card
    _complete_login(signs, sign_in_id)
    with pytest.raises(RuntimeError, match="No Claude sign-in is waiting"):
        flow.submit_code(signs, signs.sign_in(sign_in_id), "again#anything")
    assert len(token_endpoint.requests) == 1


# Failures keep the previous credentials ----------------------------------------------------------

def test_a_rejected_token_exchange_keeps_the_previous_credentials_and_fails_with_a_fixed_message(
        signs, claude_card, token_endpoint):
    _, sign_in_id = claude_card
    signs.set_credentials(sign_in_id, claude_blobs(), identity=EMAIL)
    attempt = flow.begin(signs, signs.sign_in(sign_in_id))
    token_endpoint.accepts = False
    final = flow.submit_code(signs, signs.sign_in(sign_in_id), f"rejected-code#{_state(attempt['authorization_url'])}")
    assert final["status"] == "failed"
    assert final["detail"] == FAILED
    assert "rejected-code" not in json.dumps(final)
    assert _access(signs, sign_in_id) == "previous-access"


def test_a_failed_claude_status_check_refuses_the_save(signs, claude_card, token_endpoint, fake_claude):
    _, sign_in_id = claude_card
    signs.set_credentials(sign_in_id, claude_blobs(), identity=EMAIL)
    fake_claude(verifies=False)
    final = _complete_login(signs, sign_in_id)
    assert len(token_endpoint.requests) == 1  # the exchange ran; the verification refused the save
    assert final["status"] == "failed"
    assert final["detail"] == FAILED
    assert _access(signs, sign_in_id) == "previous-access"


def test_an_account_already_on_another_card_is_refused_as_a_safe_failure(signs, claude_card, token_endpoint):
    _, first_sign_in = claude_card
    _complete_login(signs, first_sign_in)  # the first card signs in as alice
    newcomer = signs.create_account("claude", "Second")
    second_sign_in = newcomer["sign_ins"][0]["id"]
    final = _complete_login(signs, second_sign_in)  # a second card, the same account
    assert final["status"] == "failed"
    assert final["detail"] == "This Provider account is already added"
    assert signs.account(newcomer["id"])["sign_ins"][0]["state"] == "unsigned"
    assert _access(signs, first_sign_in) == ACCESS


def test_a_login_for_a_different_account_keeps_the_card_credentials(signs, claude_card, token_endpoint,
                                                                   profile_endpoint):
    account_id, sign_in_id = claude_card
    _complete_login(signs, sign_in_id)  # alice
    # Bob's tokens pass the CLI check (the access token is the same), so only the identity rule can refuse them.
    token_endpoint.reply.update(refresh_token="bob-refresh")
    profile_endpoint.reply = profile_reply("bob@example.test")
    final = _complete_login(signs, sign_in_id)  # the same card, now as bob
    assert final["status"] == "failed"
    assert final["detail"] == "This login is for a different account than this card"
    assert signs.account(account_id)["identity"] == EMAIL
    assert json.loads(stored_files(signs, sign_in_id)[".credentials.json"])["claudeAiOauth"]["refreshToken"] == REFRESH


def test_a_login_whose_profile_gives_no_email_fails_and_publishes_nothing(signs, claude_card, token_endpoint,
                                                                          profile_endpoint):
    account_id, sign_in_id = claude_card
    profile_endpoint.reply = {"account": {"uuid": "account-1"}}
    final = _complete_login(signs, sign_in_id)
    assert final["status"] == "failed"
    assert final["detail"] == NO_EMAIL
    view = signs.account(account_id)
    assert view["identity"] is None
    assert view["sign_ins"][0]["state"] == "unsigned"


# Cancel and expiry -------------------------------------------------------------------------------

def test_cancel_ends_the_attempt_and_frees_the_sign_in(signs, claude_card, token_endpoint):
    _, sign_in_id = claude_card
    _complete_login(signs, sign_in_id)  # ready, so a lease is possible once the hold is gone
    attempt = flow.begin(signs, signs.sign_in(sign_in_id))
    cancelled = flow.cancel(signs, signs.sign_in(sign_in_id))
    assert cancelled["status"] == "cancelled"
    with pytest.raises(RuntimeError, match="No Claude sign-in"):
        flow.submit_code(signs, signs.sign_in(sign_in_id), f"late-code#{_state(attempt['authorization_url'])}")
    lease = signs.lease("claude", consumer_kind="modal_sandbox", consumer_label="sandbox-a",
                        selection=sign_in_id, ttl_seconds=600)
    lease.release()


def test_an_expired_attempt_cannot_be_completed_and_drops_its_secret(signs, clock, claude_card, token_endpoint):
    _, sign_in_id = claude_card
    attempt = flow.begin(signs, signs.sign_in(sign_in_id))
    state = _state(attempt["authorization_url"])
    clock.advance(901)
    assert flow.poll(signs, signs.sign_in(sign_in_id))["status"] == "expired"
    with pytest.raises(RuntimeError, match="No Claude sign-in"):
        flow.submit_code(signs, signs.sign_in(sign_in_id), f"late-code#{state}")
    assert token_endpoint.requests == []
    with pytest.raises(RuntimeError):
        signs.login_secret(sign_in_id, attempt["id"])


# Checks ------------------------------------------------------------------------------------------

def test_check_marks_a_stored_copy_without_a_refresh_token_as_sign_in_required(signs, claude_card):
    _, sign_in_id = claude_card
    signs.set_credentials(sign_in_id, claude_blobs(refresh=""), identity=EMAIL)
    view = flow.check(signs, signs.sign_in(sign_in_id))
    assert view["sign_ins"][0]["state"] == "sign_in_required"
    assert "previous-access" not in json.dumps(view)


def test_check_gives_a_card_with_no_identity_its_email_from_the_stored_access_token(
        signs, claude_card, profile_endpoint, token_endpoint):
    account_id, sign_in_id = claude_card
    _ready_without_identity(signs, account_id, sign_in_id, claude_blobs(access="stored-access"))
    view = flow.check(signs, signs.sign_in(sign_in_id))
    assert view["identity"] == EMAIL
    assert view["identity_label"] == "email"
    assert view["sign_ins"][0]["state"] == "ready"
    assert [request["headers"]["Authorization"] for request in profile_endpoint.requests] == ["Bearer stored-access"]
    assert token_endpoint.requests == []  # a check is never a new login


def test_check_asks_the_profile_only_for_a_card_without_an_identity(signs, claude_card, profile_endpoint):
    _, sign_in_id = claude_card
    signs.set_credentials(sign_in_id, claude_blobs(), identity=EMAIL)
    assert flow.check(signs, signs.sign_in(sign_in_id))["identity"] == EMAIL
    assert profile_endpoint.requests == []


def test_check_refuses_an_email_another_card_holds_and_leaves_this_card_as_it_was(signs, claude_card,
                                                                                  profile_endpoint):
    account_id, sign_in_id = claude_card
    _ready_without_identity(signs, account_id, sign_in_id, claude_blobs())
    other = signs.create_account("claude", "Other")
    signs.set_credentials(other["sign_ins"][0]["id"], claude_blobs(), identity=EMAIL)
    with pytest.raises(RuntimeError, match="already added"):
        flow.check(signs, signs.sign_in(sign_in_id))
    view = signs.account(account_id)
    assert view["identity"] is None
    assert view["sign_ins"][0]["state"] == "ready"


def test_check_reports_a_safe_failure_when_the_profile_does_not_confirm_the_email(signs, claude_card,
                                                                                  profile_endpoint):
    account_id, sign_in_id = claude_card
    _ready_without_identity(signs, account_id, sign_in_id, claude_blobs(access="stored-access"))
    profile_endpoint.status = 401
    with pytest.raises(RuntimeError) as refused:
        flow.check(signs, signs.sign_in(sign_in_id))
    assert str(refused.value) == CHECK_NO_EMAIL
    view = signs.account(account_id)
    assert view["identity"] is None
    assert view["sign_ins"][0]["state"] == "ready"
    assert _access(signs, sign_in_id) == "stored-access"


def test_check_does_not_ask_the_profile_about_a_damaged_copy(signs, claude_card, profile_endpoint):
    account_id, sign_in_id = claude_card
    _ready_without_identity(signs, account_id, sign_in_id, claude_blobs(refresh=""))
    view = flow.check(signs, signs.sign_in(sign_in_id))
    assert view["sign_ins"][0]["state"] == "sign_in_required"
    assert profile_endpoint.requests == []


def test_check_keeps_an_intact_copy_ready(signs, claude_card):
    _, sign_in_id = claude_card
    signs.set_credentials(sign_in_id, claude_blobs(), identity=EMAIL)
    assert flow.check(signs, signs.sign_in(sign_in_id))["sign_ins"][0]["state"] == "ready"


def test_check_is_refused_for_an_unsigned_sign_in(signs, claude_card):
    _, sign_in_id = claude_card
    with pytest.raises(RuntimeError, match="not available to check"):
        flow.check(signs, signs.sign_in(sign_in_id))


@pytest.mark.parametrize("credentials, present", [
    ({"claudeAiOauth": {"accessToken": "a", "refreshToken": "r"}}, True),
    ({"claudeAiOauth": {"accessToken": "a", "refreshToken": ""}}, False),
    ({"claudeAiOauth": {"accessToken": "a"}}, False),
    ({"other": {"accessToken": "a", "refreshToken": "r"}}, False),
])
def test_claude_tokens_present_needs_the_access_and_refresh_tokens(credentials, present):
    assert claude_tokens_present({".credentials.json": json.dumps(credentials).encode()}) is present


def test_claude_tokens_present_refuses_a_missing_or_damaged_credentials_file():
    assert claude_tokens_present({}) is False
    assert claude_tokens_present({".credentials.json": b"not json"}) is False
