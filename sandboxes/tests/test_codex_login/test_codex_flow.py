"""Codex login flow against a real Sign-in store: attempts, verified publishing, cancel, expiry and checks."""

import json

import pytest

from codex_support import DEVICE_URL, SYNTHETIC_ACCESS, USER_CODE, auth_file, stored_files
from sandbox.sign_ins import SignIns

pytestmark = pytest.mark.slow_sandbox


def _ready(signs, sign_in_id):
    """Make a Sign-in ready by a direct write, so that a lease or a check has something to read."""
    signs.set_credentials(sign_in_id, {"auth.json": auth_file()}, identity="ops@example.test")


def _access(signs, sign_in_id):
    return json.loads(stored_files(signs, sign_in_id)["auth.json"])["tokens"]["access_token"]


# Attempts ----------------------------------------------------------------------------------------

def test_begin_opens_a_starting_attempt_and_queues_one_worker(signs, codex_card, deferred, recorder):
    _, sign_in_id = codex_card
    attempt = deferred.begin(signs, signs.sign_in(sign_in_id))
    assert attempt["status"] == "starting"
    assert len(recorder.calls) == 1
    assert signs.login_attempt(sign_in_id)["id"] == attempt["id"]


def test_a_repeated_begin_returns_the_live_attempt_and_queues_no_second_worker(signs, codex_card, deferred, recorder):
    _, sign_in_id = codex_card
    first = deferred.begin(signs, signs.sign_in(sign_in_id))
    again = deferred.begin(signs, signs.sign_in(sign_in_id))
    assert again["id"] == first["id"]
    assert len(recorder.calls) == 1


def test_begin_is_refused_while_the_sign_in_is_leased(signs, codex_card, deferred, recorder):
    _, sign_in_id = codex_card
    _ready(signs, sign_in_id)
    lease = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sandbox-a",
                        selection=sign_in_id, ttl_seconds=600)
    with pytest.raises(RuntimeError, match="currently in use"):
        deferred.begin(signs, signs.sign_in(sign_in_id))
    assert recorder.calls == []
    lease.release()


def test_begin_is_refused_for_a_sign_in_that_is_being_removed(signs, codex_card, deferred, recorder):
    _, sign_in_id = codex_card
    _ready(signs, sign_in_id)
    lease = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sandbox-a",
                        selection=sign_in_id, ttl_seconds=600)
    signs.remove_sign_in(sign_in_id)  # removal waits for the lease, so the row still exists
    with pytest.raises(RuntimeError, match="being removed"):
        deferred.begin(signs, signs.sign_in(sign_in_id))
    assert recorder.calls == []
    lease.release()


def test_the_pending_attempt_is_still_visible_to_a_new_service_instance(tmp_path, clock, signs, codex_card, deferred):
    _, sign_in_id = codex_card
    attempt = deferred.begin(signs, signs.sign_in(sign_in_id))
    signs.update_login(sign_in_id, attempt["id"], status="pending",
                       detail="Open the sign-in page and enter the code shown.",
                       verification_url=DEVICE_URL, user_code=USER_CODE)
    reopened = SignIns(str(tmp_path / "factory.db"), clock=clock)  # a later request, as after navigation
    shown = deferred.poll(reopened, reopened.sign_in(sign_in_id))
    assert shown["id"] == attempt["id"]
    assert shown["status"] == "pending"
    assert shown["verification_url"] == DEVICE_URL
    assert shown["user_code"] == USER_CODE


# Verified publishing -----------------------------------------------------------------------------

def test_a_verified_login_publishes_the_auth_file_as_ready_under_the_account_email(signs, codex_card, signing_in):
    account_id, sign_in_id = codex_card
    signing_in.begin(signs, signs.sign_in(sign_in_id))
    view = signs.account(account_id)
    assert view["identity"] == "alice@example.test"
    assert view["identity_label"] == "email"
    assert view["sign_ins"][0]["state"] == "ready"
    assert signs.login_attempt(sign_in_id)["status"] == "success"
    assert _access(signs, sign_in_id) == SYNTHETIC_ACCESS


@pytest.mark.parametrize("mode", ["rpc-error", "exit", "no-tokens"])
def test_a_failed_login_keeps_the_previous_credentials_and_fails_with_a_fixed_message(
        signs, codex_card, fake_codex, signing_in, mode):
    _, sign_in_id = codex_card
    signs.set_credentials(sign_in_id, {"auth.json": auth_file("previous-access", "previous-refresh")},
                          identity="ops@example.test")
    fake_codex(mode=mode)
    signing_in.begin(signs, signs.sign_in(sign_in_id))
    final = signs.login_attempt(sign_in_id)
    assert final["status"] == "failed"
    assert "sensitive" not in json.dumps(final)
    assert _access(signs, sign_in_id) == "previous-access"


def test_a_login_for_an_account_already_on_another_card_is_refused_as_a_safe_failure(signs, codex_card, signing_in):
    _, first_sign_in = codex_card
    signing_in.begin(signs, signs.sign_in(first_sign_in))  # the first card signs in as alice
    newcomer = signs.create_account("codex", "Second")
    second_sign_in = newcomer["sign_ins"][0]["id"]
    signing_in.begin(signs, signs.sign_in(second_sign_in))  # a second card, same account
    final = signs.login_attempt(second_sign_in)
    assert final["status"] == "failed"
    assert final["detail"] == "This Provider account is already added"
    assert signs.account(newcomer["id"])["sign_ins"][0]["state"] == "unsigned"
    assert _access(signs, first_sign_in) == SYNTHETIC_ACCESS


def test_a_login_for_a_different_account_keeps_the_card_credentials(signs, codex_card, fake_codex, signing_in):
    account_id, sign_in_id = codex_card
    signing_in.begin(signs, signs.sign_in(sign_in_id))  # alice
    fake_codex(email="bob@example.test", access="bob-access")
    signing_in.begin(signs, signs.sign_in(sign_in_id))  # the same card, now as bob
    final = signs.login_attempt(sign_in_id)
    assert final["status"] == "failed"
    assert final["detail"] == "This login is for a different account than this card"
    assert signs.account(account_id)["identity"] == "alice@example.test"
    assert _access(signs, sign_in_id) == SYNTHETIC_ACCESS


def test_a_device_link_outside_the_openai_hosts_is_never_shown(signs, codex_card, fake_codex, signing_in):
    _, sign_in_id = codex_card
    fake_codex(url="https://attacker.example/device")
    signing_in.begin(signs, signs.sign_in(sign_in_id))
    final = signs.login_attempt(sign_in_id)
    assert final["status"] == "failed"
    assert "attacker" not in json.dumps(final)
    assert "verification_url" not in final


# Cancel and expiry -------------------------------------------------------------------------------

def test_cancel_ends_the_attempt_and_the_queued_worker_publishes_nothing(signs, codex_card, deferred, recorder):
    account_id, sign_in_id = codex_card
    deferred.begin(signs, signs.sign_in(sign_in_id))
    cancelled = deferred.cancel(signs, signs.sign_in(sign_in_id))
    assert cancelled["status"] == "cancelled"
    recorder.run()  # the worker starts after the cancel and must stop before it publishes
    assert signs.login_attempt(sign_in_id)["status"] == "cancelled"
    view = signs.account(account_id)
    assert view["identity"] is None
    assert view["sign_ins"][0]["state"] == "unsigned"


def test_cancel_releases_the_login_hold(signs, codex_card, signing_in, deferred):
    _, sign_in_id = codex_card
    signing_in.begin(signs, signs.sign_in(sign_in_id))
    deferred.begin(signs, signs.sign_in(sign_in_id))  # a second login, queued and never run
    deferred.cancel(signs, signs.sign_in(sign_in_id))
    lease = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sandbox-a",
                        selection=sign_in_id, ttl_seconds=600)
    lease.release()


def test_an_expired_login_keeps_the_previous_credentials_and_frees_the_sign_in(
        signs, clock, codex_card, signing_in, deferred, recorder):
    _, sign_in_id = codex_card
    signing_in.begin(signs, signs.sign_in(sign_in_id))  # ready as alice
    deferred.begin(signs, signs.sign_in(sign_in_id))  # a second login, queued
    clock.advance(901)
    assert deferred.poll(signs, signs.sign_in(sign_in_id))["status"] == "expired"
    recorder.run()  # the late worker sees the expiry and publishes nothing
    assert signs.login_attempt(sign_in_id)["status"] == "expired"
    assert _access(signs, sign_in_id) == SYNTHETIC_ACCESS


# Pasted codes and checks -------------------------------------------------------------------------

def test_codex_takes_no_pasted_code(signs, codex_card, deferred):
    _, sign_in_id = codex_card
    with pytest.raises(ValueError, match="device code"):
        deferred.submit_code(signs, signs.sign_in(sign_in_id), "anything")


def test_check_marks_a_stored_copy_without_a_refresh_token_as_sign_in_required(signs, codex_card, signing_in):
    _, sign_in_id = codex_card
    signing_in.begin(signs, signs.sign_in(sign_in_id))
    stored = {"auth.json": json.dumps({"tokens": {"access_token": "only-access"}}).encode()}
    signs.set_credentials(sign_in_id, stored, identity="alice@example.test")
    view = signing_in.check(signs, signs.sign_in(sign_in_id))
    assert view["sign_ins"][0]["state"] == "sign_in_required"
    assert "only-access" not in json.dumps(view)


def test_check_keeps_an_intact_copy_ready(signs, codex_card, signing_in):
    _, sign_in_id = codex_card
    signing_in.begin(signs, signs.sign_in(sign_in_id))
    view = signing_in.check(signs, signs.sign_in(sign_in_id))
    assert view["sign_ins"][0]["state"] == "ready"


def test_check_is_refused_for_an_unsigned_sign_in(signs, codex_card, signing_in):
    _, sign_in_id = codex_card
    with pytest.raises(RuntimeError, match="not available to check"):
        signing_in.check(signs, signs.sign_in(sign_in_id))
