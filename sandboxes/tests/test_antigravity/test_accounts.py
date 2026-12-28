"""Antigravity cards: the identity rules and what public views show."""

import json

import pytest

from antigravity_support import ACCESS, EMAIL, REFRESH, SUBJECT, credentials_file, stored_blobs
from shared.antigravity_client import ANTIGRAVITY_CLIENT_SECRET

pytestmark = pytest.mark.slow_sandbox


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
