"""The pinned Antigravity CLI's parsing and worker code-slot contract, with no process or network."""

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import pytest

from antigravity_support import ACCESS, NATIVE_REFRESH, REDIRECT, authorization_url
from sandbox.antigravity import _native
from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET

pytestmark = pytest.mark.slow_sandbox


def test_submitted_code_accepts_a_plain_code_or_the_matching_callback_url():
    authorization = authorization_url("expected-state")
    assert _native.submitted_code("  ok-code-0001 \n", authorization) == "ok-code-0001"
    callback = REDIRECT + "?" + urlencode({"code": "ok-code-0001", "state": "expected-state"})
    assert _native.submitted_code(callback, authorization) == "ok-code-0001"


@pytest.mark.parametrize("value", [
    "",
    "   ",
    "has space",
    "code\nsecond-line",
    "x" * 4097,
    "https://evil.invalid/oauth-callback?code=x",
    "http://antigravity.google/oauth-callback?code=x",
    "https://antigravity.google/other?code=x",
    REDIRECT + "?state=expected-state",
    REDIRECT + "?code=one&code=two&state=expected-state",
    REDIRECT + "?code=x&state=wrong-state",
])
def test_submitted_code_rejects_wrong_origin_state_or_terminal_injection(value):
    with pytest.raises(ValueError):
        _native.submitted_code(value, authorization_url("expected-state"))


def test_authorization_url_requires_the_pinned_client_and_pkce_protocol():
    assert _native._authorization_url(f"Sign in at {authorization_url()}", ANTIGRAVITY_CLIENT_ID).startswith(
        "https://accounts.google.com/")
    assert _native._authorization_url("no url in this diagnostic", ANTIGRAVITY_CLIENT_ID) is None

    wrong_client = authorization_url().replace(ANTIGRAVITY_CLIENT_ID, "other-client")
    with pytest.raises(ValueError, match="does not match"):
        _native._authorization_url(wrong_client, ANTIGRAVITY_CLIENT_ID)
    changed = authorization_url().replace("S256", "plain")
    with pytest.raises(ValueError, match="protocol has changed"):
        _native._authorization_url(changed, ANTIGRAVITY_CLIENT_ID)


def _write_native_token(directory, raw: str):
    (directory / "antigravity-oauth-token").write_text(raw)


def test_saved_credentials_accepts_the_native_consumer_token_file(tmp_path):
    expiry = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    _write_native_token(tmp_path, json.dumps({
        "auth_method": "consumer",
        "token": {"access_token": ACCESS, "refresh_token": NATIVE_REFRESH, "expiry": expiry},
    }))

    saved = _native._saved_credentials(str(tmp_path), ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET)

    assert (saved.access_token, saved.refresh_token) == (ACCESS, NATIVE_REFRESH)
    assert (saved.client_id, saved.client_secret) == (ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET)


@pytest.mark.parametrize("raw", [
    "not json",
    json.dumps({"auth_method": "enterprise", "token": {"access_token": ACCESS, "refresh_token": NATIVE_REFRESH,
                                                       "expiry": "2099-01-01T00:00:00+00:00"}}),
    json.dumps({"auth_method": "consumer", "token": {"access_token": ACCESS, "expiry": "2099-01-01T00:00:00+00:00"}}),
    json.dumps({"auth_method": "consumer", "token": {"refresh_token": NATIVE_REFRESH, "expiry": "bad"}}),
])
def test_saved_credentials_reject_an_incompatible_native_token_file(tmp_path, raw):
    _write_native_token(tmp_path, raw)
    with pytest.raises(ValueError, match="did not save compatible"):
        _native._saved_credentials(str(tmp_path), ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET)


def test_saved_credentials_reject_a_missing_token_file(tmp_path):
    with pytest.raises(ValueError, match="did not save compatible"):
        _native._saved_credentials(str(tmp_path), ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET)


def test_a_code_slot_is_live_once_registered_and_takes_only_one_code():
    attempt_id = "test-native-code-slot"
    _native.register(attempt_id)
    try:
        assert _native.is_live(attempt_id)
        _native.submit(attempt_id, "first-code")
        with pytest.raises(ValueError, match="already completing"):
            _native.submit(attempt_id, "second-code")
    finally:
        _native.unregister(attempt_id)
    assert not _native.is_live(attempt_id)
    with pytest.raises(ValueError, match="interrupted"):
        _native.submit(attempt_id, "late-code")
