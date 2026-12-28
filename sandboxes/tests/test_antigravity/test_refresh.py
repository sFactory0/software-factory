"""Host-side refresh and checks for an Antigravity Sign-in: short shared leases, rotation saved, revocations marked."""

import time

import pytest

from antigravity_support import (
    ACCESS, EMAIL, REFRESH, ROTATED, SUBJECT, credentials_file, stored_blobs, stored_refresh, stored_version,
)
from sandbox.antigravity import FLOW, _host, _oauth, refresh_for_host
from sandbox.antigravity._models import Credentials, blob_of, credentials_of
from sandbox.providers import sign_in_blob_names
from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET

pytestmark = pytest.mark.slow_sandbox


def lease_labels(signs, sign_in_id: str) -> list[str]:
    [sign_in] = [s for card in signs.accounts("antigravity") for s in card["sign_ins"] if s["id"] == sign_in_id]
    return sorted(lease["label"] for lease in sign_in["leases"])


def test_refresh_for_host_rotates_an_expiring_token_saves_it_and_releases_the_lease(signs, google, ready_card):
    card_id, sign_in_id = ready_card("Work", refresh=REFRESH, expires_at=time.time() - 10)
    before_version = stored_version(signs, sign_in_id)

    result = refresh_for_host(signs, sign_in_id)

    assert result["refresh_token"] == ROTATED and result["access_token"] == ACCESS
    assert result["client_secret"] == ANTIGRAVITY_CLIENT_SECRET and result["expires_at"] > time.time()
    assert stored_refresh(signs, sign_in_id) == ROTATED
    assert stored_version(signs, sign_in_id) == before_version + 1
    assert lease_labels(signs, sign_in_id) == []
    assert signs.account(card_id)["sign_ins"][0]["state"] == "ready"
    [request] = google.token_requests()
    assert f"refresh_token={REFRESH}".encode() in request.content


def test_a_fresh_token_is_returned_without_contacting_google_or_saving(signs, google, ready_card):
    _, sign_in_id = ready_card("Work", refresh=REFRESH, expires_at=time.time() + 3600)
    before = stored_blobs(signs, sign_in_id)
    before_version = stored_version(signs, sign_in_id)

    result = refresh_for_host(signs, sign_in_id)

    assert result["refresh_token"] == REFRESH and result["access_token"] == ACCESS
    assert google.token_requests() == []
    assert stored_blobs(signs, sign_in_id) == before and stored_version(signs, sign_in_id) == before_version
    assert lease_labels(signs, sign_in_id) == []


def test_a_revoked_refresh_marks_the_sign_in_required_and_keeps_the_stored_credentials(signs, google, ready_card):
    _, sign_in_id = ready_card("Work", refresh=REFRESH, expires_at=time.time() - 10)
    google.token_status = 400
    google.token_body = {"error": "invalid_grant", "error_description": f"private {REFRESH}"}
    before = stored_blobs(signs, sign_in_id)
    before_version = stored_version(signs, sign_in_id)

    with pytest.raises(_oauth.AuthenticationRequired) as caught:
        refresh_for_host(signs, sign_in_id)

    assert "private" not in str(caught.value) and REFRESH not in str(caught.value)
    assert signs.sign_in(sign_in_id)["state"] == "sign_in_required"
    assert stored_blobs(signs, sign_in_id) == before and stored_version(signs, sign_in_id) == before_version
    assert lease_labels(signs, sign_in_id) == []


def test_a_temporary_refresh_failure_keeps_the_state_and_the_stored_credentials(signs, google, ready_card):
    _, sign_in_id = ready_card("Work", refresh=REFRESH, expires_at=time.time() - 10)
    google.token_status = 503
    google.token_body = {"private": f"detail {REFRESH}"}
    before = stored_blobs(signs, sign_in_id)

    with pytest.raises(ValueError, match="temporarily unavailable") as caught:
        refresh_for_host(signs, sign_in_id)

    assert REFRESH not in str(caught.value)
    assert signs.sign_in(sign_in_id)["state"] == "ready" and stored_blobs(signs, sign_in_id) == before
    assert lease_labels(signs, sign_in_id) == []


def test_a_sign_in_that_cannot_be_leased_names_the_reason_without_contacting_google(signs, google, ready_card):
    card_id, sign_in_id = ready_card("Work")
    signs.mark_sign_in_required(sign_in_id)
    with pytest.raises(ValueError, match="needs signing in again"):
        refresh_for_host(signs, sign_in_id)

    signs.set_credentials(sign_in_id, credentials_file(), identity=SUBJECT)
    signs.begin_login(sign_in_id)
    with pytest.raises(ValueError, match="sign-in is in progress"):
        refresh_for_host(signs, sign_in_id)
    signs.cancel_login(sign_in_id)

    lease = signs.lease("antigravity", consumer_kind="modal_sandbox", consumer_label="Sandbox", ttl_seconds=600)
    try:
        signs.remove_account(card_id)
        with pytest.raises(ValueError, match="being removed"):
            refresh_for_host(signs, sign_in_id)
    finally:
        lease.release()
    with pytest.raises(ValueError, match="not available right now"):
        refresh_for_host(signs, "no-such-sign-in")
    assert google.requests == []
    assert signs.accounts("antigravity") == []


def test_releasing_a_host_lease_the_store_already_dropped_is_harmless(signs, clock, ready_card):
    _, sign_in_id = ready_card("Work")
    lease = _host.acquire(signs, sign_in_id, consumer_label="Host", ttl_seconds=10)
    clock.advance(11)

    _host.release(lease)

    assert lease_labels(signs, sign_in_id) == []


def test_check_refreshes_an_expiring_credential_before_verifying_identity_and_releases_the_lease(signs, google, ready_card):
    card_id, sign_in_id = ready_card("Work", refresh=REFRESH, expires_at=time.time() - 10)

    view = FLOW.check(signs, signs.sign_in(sign_in_id))

    assert view["id"] == card_id and view["sign_ins"][0]["state"] == "ready"
    assert stored_refresh(signs, sign_in_id) == ROTATED
    assert len(google.token_requests()) == 1
    identity_request = next(r for r in google.requests if r.url.host == "www.googleapis.com")
    assert identity_request.headers["authorization"] == f"Bearer {ACCESS}"
    assert lease_labels(signs, sign_in_id) == []


def test_check_verifies_a_fresh_credential_without_a_token_request(signs, google, ready_card):
    _, sign_in_id = ready_card("Work", refresh=REFRESH, expires_at=time.time() + 3600)
    before = stored_blobs(signs, sign_in_id)

    view = FLOW.check(signs, signs.sign_in(sign_in_id))

    assert view["sign_ins"][0]["state"] == "ready"
    assert google.token_requests() == [] and stored_blobs(signs, sign_in_id) == before
    assert lease_labels(signs, sign_in_id) == []


def test_check_refuses_a_credential_for_another_google_account_and_releases_the_lease(signs, google, ready_card):
    _, sign_in_id = ready_card("Work", identity=SUBJECT, expires_at=time.time() + 3600)
    google.identity_body = {"sub": "google-sub-other", "email": EMAIL, "verified_email": True}
    before = stored_blobs(signs, sign_in_id)

    with pytest.raises(RuntimeError, match="different Google account"):
        FLOW.check(signs, signs.sign_in(sign_in_id))

    assert stored_blobs(signs, sign_in_id) == before and signs.sign_in(sign_in_id)["state"] == "ready"
    assert lease_labels(signs, sign_in_id) == []


def test_check_marks_a_revoked_refresh_credential_required_and_keeps_the_blob(signs, google, ready_card):
    _, sign_in_id = ready_card("Work", refresh=REFRESH, expires_at=time.time() - 10)
    google.token_status = 400
    google.token_body = {"error": "invalid_grant"}
    before = stored_blobs(signs, sign_in_id)

    view = FLOW.check(signs, signs.sign_in(sign_in_id))

    assert view["sign_ins"][0]["state"] == "sign_in_required"
    assert stored_blobs(signs, sign_in_id) == before and lease_labels(signs, sign_in_id) == []
    assert not any(r.url.host == "www.googleapis.com" for r in google.requests)


@pytest.mark.parametrize("google_status, token_status", [(503, 200), (200, 503)])
def test_check_reports_an_unverifiable_google_answer_without_changing_the_sign_in(
        signs, google, ready_card, google_status, token_status):
    expires_at = time.time() - 10 if token_status == 503 else time.time() + 3600
    _, sign_in_id = ready_card("Work", expires_at=expires_at)
    google.identity_status = google_status
    google.token_status = token_status
    before = stored_blobs(signs, sign_in_id)

    with pytest.raises(RuntimeError, match="could not be checked right now"):
        FLOW.check(signs, signs.sign_in(sign_in_id))

    assert signs.sign_in(sign_in_id)["state"] == "ready"
    assert stored_blobs(signs, sign_in_id) == before and lease_labels(signs, sign_in_id) == []


def test_credentials_blob_round_trips_and_unreadable_blobs_are_refused():
    credentials = Credentials(refresh_token=REFRESH, client_id=ANTIGRAVITY_CLIENT_ID,
                              client_secret=ANTIGRAVITY_CLIENT_SECRET)
    files = blob_of(credentials)

    assert set(files) == set(sign_in_blob_names("antigravity"))
    assert credentials_of(files) == credentials
    assert REFRESH not in repr(credentials) and ANTIGRAVITY_CLIENT_SECRET not in repr(credentials)
    for bad in ({}, {"credentials.json": b"not json"}, {"credentials.json": b'{"refresh_token": "only"}'}):
        with pytest.raises(ValueError, match="unreadable"):
            credentials_of(bad)


def test_oauth_refresh_rotates_or_keeps_the_refresh_token(google):
    credentials = Credentials(access_token=ACCESS, refresh_token=REFRESH, client_id=ANTIGRAVITY_CLIENT_ID,
                              client_secret=ANTIGRAVITY_CLIENT_SECRET)
    google.token_body = {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 120}
    rotated = _oauth.refresh(credentials)
    assert (rotated.access_token, rotated.refresh_token) == ("new-access", "new-refresh")
    assert rotated.expires_at > time.time() + 100

    google.token_body = {"access_token": "newer-access", "expires_in": 120}
    assert _oauth.refresh(credentials).refresh_token == REFRESH

    missing = Credentials(refresh_token=REFRESH, client_id="", client_secret="")
    with pytest.raises(ValueError, match="client credentials are not configured"):
        _oauth.refresh(missing)
    assert len(google.token_requests()) == 2


def test_oauth_refresh_redacts_revocation_and_server_failures(google):
    credentials = Credentials(refresh_token=REFRESH, client_id=ANTIGRAVITY_CLIENT_ID,
                              client_secret=ANTIGRAVITY_CLIENT_SECRET)
    google.token_status, google.token_body = 400, {"error": "invalid_grant", "error_description": REFRESH}
    with pytest.raises(_oauth.AuthenticationRequired) as revoked:
        _oauth.refresh(credentials)
    assert REFRESH not in str(revoked.value) and "Settings → Providers" in str(revoked.value)

    google.token_status, google.token_body = 503, {"echo": REFRESH}
    with pytest.raises(ValueError, match="temporarily unavailable") as unavailable:
        _oauth.refresh(credentials)
    assert REFRESH not in str(unavailable.value)


def test_oauth_identity_checks_verification_and_never_reports_the_access_token(google):
    assert _oauth.identity(ACCESS) == (SUBJECT, EMAIL)
    assert google.requests[-1].headers["authorization"] == f"Bearer {ACCESS}"

    google.identity_status = 401
    with pytest.raises(_oauth.AuthenticationRequired):
        _oauth.identity(ACCESS)

    google.identity_status = 200
    google.identity_body = {"sub": SUBJECT, "email": EMAIL, "verified_email": False}
    with pytest.raises(ValueError, match="could not be verified") as unverified:
        _oauth.identity(ACCESS)
    assert ACCESS not in str(unverified.value)

    google.identity_body = {"sub": SUBJECT, "email": "", "verified_email": True}
    with pytest.raises(ValueError):
        _oauth.identity(ACCESS)
