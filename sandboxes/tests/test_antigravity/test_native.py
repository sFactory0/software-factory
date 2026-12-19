"""The Antigravity login through FLOW: a real native worker process against a synthetic CLI and a scripted Google."""

import json
import time
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from antigravity_support import EMAIL, NATIVE_REFRESH, REDIRECT, ROTATED, SUBJECT, authorization_url, stored_blobs, stored_version
from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID
from sandbox.antigravity import AntigravityFlow, _native, recover_interrupted_logins
from sandbox.antigravity._flow import NOT_STARTED, RESTARTED

pytestmark = pytest.mark.slow_sandbox


def wait_for(predicate, message: str) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    pytest.fail(message)


def stored(signs, sign_in_id: str) -> dict:
    return stored_blobs(signs, sign_in_id)


def version(signs, sign_in_id: str) -> int:
    return stored_version(signs, sign_in_id)


def wait_pending(signs, sign_in_id: str) -> dict:
    wait_for(lambda: (signs.login_attempt(sign_in_id) or {}).get("status") == "pending", "the sign-in URL never arrived")
    return signs.login_attempt(sign_in_id)


def wait_status(signs, sign_in_id: str, status: str) -> dict:
    wait_for(lambda: (signs.login_attempt(sign_in_id) or {}).get("status") == status, f"the attempt never reached {status}")
    return signs.login_attempt(sign_in_id)


def test_a_login_publishes_only_after_its_identity_is_verified(signs, flow, google):
    card = signs.create_account("antigravity", "Work")
    sign_in = signs.sign_in(card["sign_ins"][0]["id"])
    assert flow.begin(signs, sign_in)["status"] == "starting"
    attempt = wait_pending(signs, sign_in["id"])
    assert attempt["authorization_url"].startswith("https://accounts.google.com/")
    assert signs.sign_in(sign_in["id"])["state"] == "unsigned", "nothing is saved before the code is exchanged"

    flow.submit_code(signs, sign_in, "ok-code-0001")
    wait_for(lambda: signs.sign_in(sign_in["id"])["state"] == "ready", "the verified login was never published")

    view = signs.account(card["id"])
    assert (view["identity"], view["identity_label"]) == (SUBJECT, EMAIL)
    assert wait_status(signs, sign_in["id"], "success")["status"] == "success"
    blob = json.loads(stored(signs, sign_in["id"])["credentials.json"])
    assert blob["refresh_token"] == ROTATED and blob["client_id"] == ANTIGRAVITY_CLIENT_ID
    [token_request] = google.token_requests()
    assert f"refresh_token={NATIVE_REFRESH}".encode() in token_request.content, "the exchange used the native token"


def test_a_failed_login_keeps_the_saved_credential_untouched(signs, flow, ready_card, google):
    _, sign_in_id = ready_card("Work", refresh="synthetic-saved-refresh")
    before = stored(signs, sign_in_id), version(signs, sign_in_id)
    sign_in = signs.sign_in(sign_in_id)
    flow.begin(signs, sign_in)
    wait_pending(signs, sign_in_id)

    flow.submit_code(signs, sign_in, "fail")
    failed = wait_status(signs, sign_in_id, "failed")

    assert "diagnostic" not in json.dumps(failed), "native diagnostics are never shown"
    assert (stored(signs, sign_in_id), version(signs, sign_in_id)) == before
    assert signs.sign_in(sign_in_id)["state"] == "ready"


def test_cancelling_stops_the_native_process_and_keeps_the_saved_credential(signs, flow, ready_card, cli):
    _, sign_in_id = ready_card("Work", refresh="synthetic-saved-refresh")
    before = stored(signs, sign_in_id)
    sign_in = signs.sign_in(sign_in_id)
    flow.begin(signs, sign_in)
    attempt_id = wait_pending(signs, sign_in_id)["id"]

    assert flow.cancel(signs, sign_in)["status"] == "cancelled"
    wait_for(lambda: cli[0][0].poll() is not None, "cancelling did not stop the native process")
    wait_for(lambda: not _native.is_live(attempt_id), "the cancelled worker never finished")
    assert stored(signs, sign_in_id) == before
    assert signs.sign_in(sign_in_id)["state"] == "ready"


def test_a_google_account_already_on_another_card_fails_the_attempt_and_leaves_the_card_unsigned(signs, flow, ready_card, google):
    ready_card("Existing", identity=SUBJECT)
    card = signs.create_account("antigravity", "Second")
    sign_in = signs.sign_in(card["sign_ins"][0]["id"])
    flow.begin(signs, sign_in)
    wait_pending(signs, sign_in["id"])

    flow.submit_code(signs, sign_in, "ok-code-0001")
    failed = wait_status(signs, sign_in["id"], "failed")

    assert failed["detail"] == "This Provider account is already added"
    assert signs.sign_in(sign_in["id"])["state"] == "unsigned"
    assert signs.account(card["id"])["identity"] is None


def test_a_second_begin_returns_the_running_attempt_and_starts_no_second_worker(signs, idle_flow, no_worker):
    card = signs.create_account("antigravity", "Fresh")
    sign_in = signs.sign_in(card["sign_ins"][0]["id"])
    first = idle_flow.begin(signs, sign_in)
    second = idle_flow.begin(signs, sign_in)
    assert second["id"] == first["id"]
    assert len(no_worker.calls) == 1, "a double click must not start a second worker"


def test_an_attempt_left_by_a_restart_is_replaced_when_the_sign_in_is_begun_again(signs, idle_flow, no_worker):
    card = signs.create_account("antigravity", "Fresh")
    sign_in = signs.sign_in(card["sign_ins"][0]["id"])
    orphan = signs.begin_login(sign_in["id"])
    signs.update_login(sign_in["id"], orphan["id"], status="pending", authorization_url=authorization_url())

    attempt = idle_flow.begin(signs, sign_in)

    assert attempt["id"] != orphan["id"], "an attempt with no worker in this process cannot finish"
    assert signs.login_attempt(sign_in["id"])["id"] == attempt["id"]
    assert len(no_worker.calls) == 1


def test_recovery_at_startup_fails_every_login_still_in_flight(signs):
    card = signs.create_account("antigravity", "Fresh")
    sign_in_id = card["sign_ins"][0]["id"]
    orphan = signs.begin_login(sign_in_id)
    signs.update_login(sign_in_id, orphan["id"], status="pending", authorization_url=authorization_url())

    recover_interrupted_logins(SimpleNamespace(database=signs.database))

    assert signs.login_attempt(sign_in_id)["status"] == "failed"
    assert signs.login_attempt(sign_in_id)["detail"] == RESTARTED


def test_begin_without_the_native_cli_creates_no_attempt(signs, idle_flow, monkeypatch):
    card = signs.create_account("antigravity", "Fresh")
    sign_in = signs.sign_in(card["sign_ins"][0]["id"])

    def missing():
        raise ValueError("The pinned Antigravity CLI is not installed on the Factory Host.")

    monkeypatch.setattr(_native, "cli_path", missing)
    with pytest.raises(ValueError, match="not installed"):
        idle_flow.begin(signs, sign_in)
    assert signs.login_attempt(sign_in["id"]) is None


def test_a_callback_for_another_attempt_is_refused_and_the_attempt_keeps_waiting(signs, idle_flow, no_worker):
    card = signs.create_account("antigravity", "Fresh")
    sign_in = signs.sign_in(card["sign_ins"][0]["id"])
    attempt = idle_flow.begin(signs, sign_in)
    signs.update_login(sign_in["id"], attempt["id"], status="pending", authorization_url=authorization_url("expected-state"))
    other = REDIRECT + "?" + urlencode({"code": "ok-code-0001", "state": "other-state"})

    with pytest.raises(ValueError, match="another login attempt"):
        idle_flow.submit_code(signs, sign_in, other)
    assert signs.login_attempt(sign_in["id"])["status"] == "pending"


def test_one_code_is_exchanged_at_most_once(signs, idle_flow, no_worker):
    card = signs.create_account("antigravity", "Fresh")
    sign_in = signs.sign_in(card["sign_ins"][0]["id"])
    attempt = idle_flow.begin(signs, sign_in)
    signs.update_login(sign_in["id"], attempt["id"], status="pending", authorization_url=authorization_url())
    idle_flow.submit_code(signs, sign_in, "ok-code-0001")

    with pytest.raises(RuntimeError):
        idle_flow.submit_code(signs, sign_in, "ok-code-0002")
    assert signs.login_attempt(sign_in["id"])["status"] == "saving"


def test_a_worker_that_cannot_start_fails_the_attempt_and_says_so(signs):
    card = signs.create_account("antigravity", "Fresh")
    sign_in = signs.sign_in(card["sign_ins"][0]["id"])

    def broken(*args):
        raise RuntimeError("no worker slot")

    with pytest.raises(ValueError, match="could not start"):
        AntigravityFlow(dispatch=broken).begin(signs, sign_in)
    attempt = signs.login_attempt(sign_in["id"])
    assert attempt["status"] == "failed" and attempt["detail"] == NOT_STARTED
