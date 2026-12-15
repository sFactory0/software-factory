"""OpenCode's Shared Sign-in: a key is verified before it is saved, checked without a model request, and shown only by its last four characters."""

import json

import httpx
import pytest

from opencode_support import KEY, OTHER, stored_key
from sandbox.opencode import (
    FLOW, KeyRefused, KeyRejected, KeyUnverified, OpenCodeFlow, SignInUnavailable, SubscriptionRequired, Unavailable,
    fetch_usage, save_key,
)
from sandbox.opencode._usage import USAGE_URL
from sandbox.sign_ins._flows import flow_for


def test_the_registry_reaches_this_flow_as_the_provider_login(signs):
    assert flow_for("opencode") is FLOW


def test_begin_asks_for_the_key_and_starts_no_attempt(signs, card):
    with pytest.raises(ValueError, match="Paste the OpenCode Go API key"):
        FLOW.begin(signs, signs.sign_in(card))
    assert signs.login_attempt(card) is None


def test_a_sign_in_code_is_refused_and_cancelling_ends_nothing(signs, card, usage):
    flow = OpenCodeFlow(fetch=usage)
    with pytest.raises(ValueError, match="API key, not a sign-in code"):
        flow.submit_code(signs, signs.sign_in(card), "123456")
    assert flow.cancel(signs, signs.sign_in(card)) is None


def test_a_new_key_is_verified_while_the_saved_key_is_still_the_stored_one(signs, card):
    seen_during_check = []

    def verify(key):
        seen_during_check.append(stored_key(signs, card))
        return {"usage": {}}

    OpenCodeFlow(fetch=verify).set_key(signs, signs.sign_in(card), OTHER)

    assert seen_during_check == [KEY]
    assert stored_key(signs, card) == OTHER


@pytest.mark.parametrize("refusal, reason, text", [
    (KeyRejected("rejected"), "rejected", "OpenCode rejected the API key."),
    (SubscriptionRequired("no plan"), "no_subscription", "No active OpenCode Go subscription."),
])
def test_a_key_opencode_refuses_is_not_saved(signs, card, usage, refusal, reason, text):
    usage.outcome = refusal
    with pytest.raises(KeyRefused) as caught:
        OpenCodeFlow(fetch=usage).set_key(signs, signs.sign_in(card), OTHER)
    assert (caught.value.reason, str(caught.value)) == (reason, text)
    assert stored_key(signs, card) == KEY


def test_an_unreachable_opencode_saves_nothing_and_says_so(signs, card, usage):
    usage.outcome = Unavailable("network")
    with pytest.raises(KeyUnverified, match="was not checked"):
        OpenCodeFlow(fetch=usage).set_key(signs, signs.sign_in(card), OTHER)
    assert stored_key(signs, card) == KEY


@pytest.mark.parametrize("bad", ["", "   ", "has space-0123456789", "tab\tkey-0123456789", "x" * 513, "kéy-0123456789abc"])
def test_an_impossible_key_is_refused_before_any_request_to_opencode(signs, card, usage, bad):
    with pytest.raises(KeyRefused) as caught:
        OpenCodeFlow(fetch=usage).set_key(signs, signs.sign_in(card), bad)
    assert caught.value.reason == "invalid"
    assert usage.calls == []
    assert stored_key(signs, card) == KEY


def test_a_512_character_key_is_accepted(signs, card, usage):
    key = "k" * 512
    OpenCodeFlow(fetch=usage).set_key(signs, signs.sign_in(card), key)
    assert usage.calls == [key] and stored_key(signs, card) == key


def test_the_hint_is_the_last_four_characters_of_a_long_key(signs, card, usage):
    OpenCodeFlow(fetch=usage).set_key(signs, signs.sign_in(card), OTHER)
    assert signs.sign_in(card)["account_hint"] == OTHER[-4:]


def test_a_short_key_never_shows_the_hint_of_the_key_it_replaced(signs, card, usage):
    OpenCodeFlow(fetch=usage).set_key(signs, signs.sign_in(card), "sk-1234567")
    assert not signs.sign_in(card)["account_hint"]
    assert KEY[-4:] not in json.dumps(signs.sign_in(card))


def test_no_public_view_ever_shows_the_key(signs, card):
    text = json.dumps([signs.accounts("opencode"), signs.eligibility("opencode"), signs.sign_in(card)])
    assert KEY not in text


def test_check_sends_one_usage_request_with_the_saved_key_and_no_model_request(signs, card):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"usage": {"rolling": {"percent": 1}}})

    transport = httpx.MockTransport(handler)
    view = OpenCodeFlow(fetch=lambda key: fetch_usage(key, transport=transport)).check(signs, signs.sign_in(card))

    [request] = requests
    assert str(request.url) == USAGE_URL and request.headers["authorization"] == f"Bearer {KEY}"
    assert view["sign_ins"][0]["state"] == "ready"


@pytest.mark.parametrize("refusal", [KeyRejected("rejected"), SubscriptionRequired("no plan")])
def test_a_refused_key_found_by_check_marks_the_sign_in_and_keeps_its_name_and_key(signs, card, usage, refusal):
    usage.outcome = refusal
    view = OpenCodeFlow(fetch=usage).check(signs, signs.sign_in(card))

    assert view["sign_ins"][0]["state"] == "sign_in_required"
    assert view["name"] == "OpenCode" and stored_key(signs, card) == KEY


def test_a_transient_check_failure_leaves_the_status_alone(signs, card, usage):
    usage.outcome = Unavailable("timeout")
    with pytest.raises(KeyUnverified):
        OpenCodeFlow(fetch=usage).check(signs, signs.sign_in(card))
    assert signs.sign_in(card)["state"] == "ready"


def test_a_key_that_needs_entering_again_cannot_be_checked(signs, card, usage):
    signs.mark_sign_in_required(card)
    with pytest.raises(SignInUnavailable, match="entered again"):
        OpenCodeFlow(fetch=usage).check(signs, signs.sign_in(card))
    assert usage.calls == []


def test_set_key_without_a_key_is_refused_before_contacting_opencode(signs, card, usage):
    with pytest.raises(KeyRefused) as caught:
        OpenCodeFlow(fetch=usage).set_key(signs, signs.sign_in(card), None)
    assert caught.value.reason == "invalid" and usage.calls == [] and stored_key(signs, card) == KEY


def test_save_key_strips_the_key_and_replaces_or_reactivates_the_primary_card(signs, usage):
    assert save_key(signs, f"  {KEY}\n", fetch=usage) == "added"
    assert usage.calls == [KEY]
    [card] = signs.accounts("opencode")
    sign_in_id = card["sign_ins"][0]["id"]
    signs.mark_sign_in_required(sign_in_id)

    assert save_key(signs, OTHER, fetch=usage) == "replaced"

    assert signs.sign_in(sign_in_id)["state"] == "ready"
    assert signs.sign_in(sign_in_id)["account_hint"] == OTHER[-4:]
    assert stored_key(signs, sign_in_id) == OTHER
    assert [c["id"] for c in signs.accounts("opencode")] == [card["id"]]


def test_saving_a_key_on_an_existing_unsigned_card_is_reported_as_added(signs, usage):
    card = signs.create_account("opencode", "OpenCode")
    assert save_key(signs, KEY, fetch=usage) == "added"
    assert [c["id"] for c in signs.accounts("opencode")] == [card["id"]]
    assert signs.sign_in(card["sign_ins"][0]["id"])["state"] == "ready"
