"""Codex worker rules: device links, token presence, the account email and the liveness window of the RPC."""

import json

import pytest

from codex_support import DEVICE_URL, USER_CODE, auth_file
from sandbox.codex_login._rpc import LoginStopped
from sandbox.codex_login._worker import _show_device, account_email, device_url_allowed, liveness, tokens_present

pytestmark = pytest.mark.slow_sandbox


@pytest.mark.parametrize("url, allowed", [
    ("https://auth.openai.com/codex/device", True),
    ("https://chatgpt.com/device", True),
    ("http://auth.openai.com/codex/device", False),
    ("https://auth.openai.com.attacker.example/device", False),
    ("https://user:secret@auth.openai.com/device", False),
    ("https://attacker.example/device", False),
    (None, False),
])
def test_device_links_must_be_https_on_an_openai_host(url, allowed):
    assert device_url_allowed(url) is allowed


@pytest.mark.parametrize("auth, present", [
    (auth_file(), True),
    (auth_file(refresh=""), False),
    (json.dumps({"tokens": {"access_token": "only-access"}}).encode(), False),
    (json.dumps({"account": {"email": "alice@example.test"}}).encode(), False),
    (b"not json", False),
    (b"[]", False),
    (None, False),
])
def test_tokens_present_needs_both_the_access_and_the_refresh_token(auth, present):
    assert tokens_present(auth) is present


def test_the_account_email_is_read_only_from_the_account_record():
    assert account_email({"account": {"type": "chatgpt", "email": "alice@example.test"}}) == "alice@example.test"
    assert account_email({"account": {"type": "apiKey"}}) is None
    assert account_email({}) is None
    assert account_email(None) is None
    assert account_email({"account": {"email": "x" * 400}}) == "x" * 320


def test_liveness_reports_a_cancelled_or_replaced_attempt_once_its_window_passes(signs, codex_card):
    _, sign_in_id = codex_card
    attempt = signs.begin_login(sign_in_id)
    now = [0.0]
    active = liveness(signs, sign_in_id, attempt["id"], clock=lambda: now[0])
    assert active() is True
    signs.cancel_login(sign_in_id)
    assert active() is True  # the answer is reused inside the two-second window
    now[0] = 2.0
    assert active() is False
    replacement = signs.begin_login(sign_in_id)
    assert replacement["id"] != attempt["id"]
    fresh = liveness(signs, sign_in_id, attempt["id"], clock=lambda: now[0])
    assert fresh() is False  # an old attempt id is never live again


def test_the_device_code_is_shown_as_a_pending_attempt(signs, codex_card):
    _, sign_in_id = codex_card
    attempt = signs.begin_login(sign_in_id)
    _show_device(signs, sign_in_id, attempt["id"], {"verificationUrl": DEVICE_URL, "userCode": USER_CODE})
    shown = signs.login_attempt(sign_in_id)
    assert shown["status"] == "pending"
    assert shown["verification_url"] == DEVICE_URL
    assert shown["user_code"] == USER_CODE


def test_a_cancelled_attempt_stops_the_device_step_before_any_code_is_shown(signs, codex_card):
    _, sign_in_id = codex_card
    attempt = signs.begin_login(sign_in_id)
    signs.cancel_login(sign_in_id)
    with pytest.raises(LoginStopped):
        _show_device(signs, sign_in_id, attempt["id"], {"verificationUrl": DEVICE_URL, "userCode": USER_CODE})
    assert "user_code" not in (signs.login_attempt(sign_in_id) or {})
