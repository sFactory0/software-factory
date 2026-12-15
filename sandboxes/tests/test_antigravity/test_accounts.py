"""Antigravity cards: the identity rules, what public views show, and a Credentials Transfer's carry and arrival (ADR 0132)."""

import json

import pytest

from antigravity_support import ACCESS, EMAIL, REFRESH, SUBJECT, credentials_file, stored_blobs
from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET
from sandbox.antigravity._transfer import AlreadyPresent, add_transferred, carried


def labels(signs, card_id: str) -> list[str]:
    [sign_in] = signs.account(card_id)["sign_ins"]
    return sorted(lease["label"] for lease in sign_in["leases"])


def test_a_second_card_cannot_publish_a_google_account_the_first_card_holds(signs, ready_card):
    ready_card("First", identity=SUBJECT)
    card = signs.create_account("antigravity", "Second")
    sign_in_id = card["sign_ins"][0]["id"]
    attempt = signs.begin_login(sign_in_id)

    with pytest.raises(RuntimeError, match="already added"):
        signs.publish_login(sign_in_id, attempt["id"], credentials_file(), identity=SUBJECT, identity_label=EMAIL)

    assert signs.sign_in(sign_in_id)["state"] == "unsigned"
    assert signs.account(card["id"])["identity"] is None


def test_a_card_that_holds_an_identity_refuses_a_login_for_another_google_account(signs, ready_card):
    _, sign_in_id = ready_card("Work", identity=SUBJECT)
    before = stored_blobs(signs, sign_in_id)
    attempt = signs.begin_login(sign_in_id)

    with pytest.raises(RuntimeError, match="different account"):
        signs.publish_login(sign_in_id, attempt["id"], credentials_file(refresh="other"), identity="google-sub-9999", identity_label=EMAIL)

    assert stored_blobs(signs, sign_in_id) == before


def test_public_views_never_show_a_token_or_a_client_secret(signs, ready_card):
    ready_card()
    text = json.dumps([signs.accounts("antigravity"), signs.eligibility("antigravity")])
    for secret in (REFRESH, ACCESS, ANTIGRAVITY_CLIENT_SECRET):
        assert secret not in text


def test_carried_lists_only_ready_sign_ins_with_the_credentials_to_move(signs, ready_card):
    card_id, _ = ready_card("Ready", identity=SUBJECT)
    _, stale = ready_card("Stale", identity="google-sub-0002")
    signs.mark_sign_in_required(stale)

    [item] = carried(signs)

    assert item == {
        "name": "Ready", "email": signs.account(card_id)["identity_label"], "subject": SUBJECT,
        "refresh_token": REFRESH, "client_id": ANTIGRAVITY_CLIENT_ID, "client_secret": ANTIGRAVITY_CLIENT_SECRET,
    }


def test_carrying_leaves_no_lease_behind(signs, ready_card):
    card_id, _ = ready_card(identity=SUBJECT)
    carried(signs)
    assert labels(signs, card_id) == []


def test_an_arrived_sign_in_becomes_a_card_without_contacting_google(signs, google):
    add_transferred(signs, name="Arrived", subject=SUBJECT, refresh_token=REFRESH,
                    client_id=ANTIGRAVITY_CLIENT_ID, client_secret=ANTIGRAVITY_CLIENT_SECRET)

    assert google.requests == []
    [card] = signs.accounts("antigravity")
    sign_in_id = card["sign_ins"][0]["id"]
    assert (card["name"], card["identity"], card["sign_ins"][0]["state"]) == ("Arrived", SUBJECT, "ready")
    stored = json.loads(stored_blobs(signs, sign_in_id)["credentials.json"])
    assert (stored["refresh_token"], stored["access_token"]) == (REFRESH, "")


def test_an_arrived_sign_in_for_a_google_account_already_here_is_refused_and_creates_nothing(signs, ready_card):
    ready_card("Here", identity=SUBJECT)

    with pytest.raises(AlreadyPresent, match="already has an Antigravity Sign-in"):
        add_transferred(signs, name="Arrived", subject=SUBJECT, refresh_token=REFRESH,
                        client_id=ANTIGRAVITY_CLIENT_ID, client_secret=ANTIGRAVITY_CLIENT_SECRET)

    assert len(signs.accounts("antigravity")) == 1


def test_a_refused_write_leaves_no_empty_card_behind(signs, monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError("This Provider account is already added")

    monkeypatch.setattr(signs, "set_credentials", refuse)
    with pytest.raises(RuntimeError):
        add_transferred(signs, name="Arrived", subject=SUBJECT, refresh_token=REFRESH,
                        client_id=ANTIGRAVITY_CLIENT_ID, client_secret=ANTIGRAVITY_CLIENT_SECRET)

    assert signs.accounts("antigravity") == []


def test_an_arrived_sign_in_with_no_name_is_refused_before_any_card_is_made(signs):
    with pytest.raises(ValueError):
        add_transferred(signs, name="   ", subject=SUBJECT, refresh_token=REFRESH,
                        client_id=ANTIGRAVITY_CLIENT_ID, client_secret=ANTIGRAVITY_CLIENT_SECRET)
    assert signs.accounts("antigravity") == []


def test_an_arrived_sign_in_without_a_google_subject_is_added_unidentified(signs):
    add_transferred(signs, name="Unconfirmed", subject=None, refresh_token=REFRESH,
                    client_id=ANTIGRAVITY_CLIENT_ID, client_secret=ANTIGRAVITY_CLIENT_SECRET)

    [card] = signs.accounts("antigravity")
    assert card["identity"] is None and card["sign_ins"][0]["state"] == "ready"
