"""Modal Profiles: verify before storing, immutable names, exactly one default, replaceable tokens."""

import logging

import pytest

from modal_profile_support import EVERY_SECRET, ID, OTHER_ID, OTHER_SECRET, SECRET, THIRD_ID, THIRD_SECRET, Rejected, Unavailable
from sandbox.host_config import ModalProfiles
from sandbox.host_config._errors import Conflict, UnknownProfile

pytestmark = pytest.mark.slow_sandbox


def names(profiles):
    return [item["name"] for item in profiles.overview()["profiles"]]


def defaults(profiles):
    return [item["name"] for item in profiles.overview()["profiles"] if item["default"]]


def stored(profiles):
    return {entry.name: (entry.token_id, entry.token_secret) for entry in profiles.entries()}


def test_a_profile_is_verified_with_its_token_pair_and_then_stored(profiles, verifier):
    result = profiles.add("work", ID, SECRET, "dev")
    assert verifier.calls == [(ID, SECRET)]
    assert result["profiles"][0]["name"] == "work" and result["profiles"][0]["environment"] == "dev"
    assert stored(profiles) == {"work": (ID, SECRET)}


def test_the_environment_defaults_to_main_and_names_are_lowercased(profiles):
    result = profiles.add(" Work-2 ", ID, SECRET)
    assert result["profiles"][0]["name"] == "work-2" and result["profiles"][0]["environment"] == "main"


@pytest.mark.parametrize("outcome", [
    Rejected("Modal rejected this token ID and secret."),
    Unavailable("Modal could not be reached, so these credentials were not checked. Try again."),
    RuntimeError(f"boom {SECRET}"),
])
def test_a_failed_verification_stores_nothing(profiles, verifier, outcome):
    verifier.outcome = outcome
    with pytest.raises((Rejected, Unavailable)) as raised:
        profiles.add("work", ID, SECRET)
    assert names(profiles) == [] and profiles.default_name() is None
    assert SECRET not in str(raised.value) and ID not in str(raised.value)


def test_a_verifier_message_that_carries_a_credential_is_replaced(profiles, verifier):
    verifier.outcome = Rejected(f"bad {SECRET} for {ID}")
    with pytest.raises(Rejected) as raised:
        profiles.add("work", ID, SECRET)
    assert SECRET not in str(raised.value) and ID not in str(raised.value)


def test_a_failed_replacement_keeps_the_stored_token(profiles, verifier):
    profiles.add("work", ID, SECRET)
    verifier.outcome = Rejected("Modal rejected this token ID and secret.")
    with pytest.raises(Rejected):
        profiles.update_token("work", OTHER_ID, OTHER_SECRET)
    assert stored(profiles) == {"work": (ID, SECRET)}


@pytest.mark.parametrize("name", ["", "   ", "has space", "UPPER/slash", "-leading", "x" * 41, "naïve"])
def test_an_invalid_name_is_refused_before_modal_is_asked(profiles, verifier, name):
    with pytest.raises(Rejected):
        profiles.add(name, ID, SECRET)
    assert verifier.calls == [] and names(profiles) == []


@pytest.mark.parametrize("token_id, token_secret", [("", SECRET), (ID, ""), (ID, "two\nlines"), ("a" * 9000, SECRET)])
def test_an_empty_or_malformed_token_is_refused_before_modal_is_asked(profiles, verifier, token_id, token_secret):
    with pytest.raises(Rejected):
        profiles.add("work", token_id, token_secret)
    assert verifier.calls == [] and names(profiles) == []


def test_a_name_cannot_be_reused_and_the_original_is_untouched(profiles, verifier):
    profiles.add("work", ID, SECRET, "dev")
    verifier.calls.clear()
    with pytest.raises(Conflict):
        profiles.add("work", OTHER_ID, OTHER_SECRET, "prod")
    assert verifier.calls == [] and stored(profiles) == {"work": (ID, SECRET)}
    assert profiles.overview()["profiles"][0]["environment"] == "dev"


def test_a_token_replacement_changes_the_pair_and_nothing_else(profiles):
    profiles.add("work", ID, SECRET, "dev")
    profiles.add("play", OTHER_ID, OTHER_SECRET)
    profiles.update_token("work", THIRD_ID, THIRD_SECRET)
    assert stored(profiles) == {"work": (THIRD_ID, THIRD_SECRET), "play": (OTHER_ID, OTHER_SECRET)}
    work = profiles.overview()["profiles"][0]
    assert (work["name"], work["environment"], work["default"], work["source"]) == ("work", "dev", True, "saved")


def test_there_is_always_exactly_one_default(profiles):
    assert defaults(profiles) == []
    profiles.add("first", ID, SECRET)
    profiles.add("second", OTHER_ID, OTHER_SECRET)
    profiles.add("third", THIRD_ID, THIRD_SECRET)
    assert defaults(profiles) == ["first"]
    profiles.set_default("third")
    assert defaults(profiles) == ["third"] and profiles.overview()["default"] == "third"
    profiles.set_default("third")
    assert defaults(profiles) == ["third"]


def test_the_default_cannot_be_removed_while_others_remain(profiles):
    profiles.add("first", ID, SECRET)
    profiles.add("second", OTHER_ID, OTHER_SECRET)
    with pytest.raises(Conflict, match="Choose another default"):
        profiles.remove("first")
    profiles.set_default("second")
    profiles.remove("first")
    assert names(profiles) == ["second"] and defaults(profiles) == ["second"]


def test_the_only_profile_can_be_removed_and_a_later_one_becomes_the_default(profiles):
    profiles.add("only", ID, SECRET)
    profiles.remove("only")
    assert names(profiles) == []
    profiles.add("next", OTHER_ID, OTHER_SECRET)
    assert defaults(profiles) == ["next"]


def test_unknown_names_are_reported(profiles):
    for action in (lambda: profiles.update_token("ghost", ID, SECRET), lambda: profiles.set_default("ghost"), lambda: profiles.remove("ghost")):
        with pytest.raises(UnknownProfile):
            action()


def test_profiles_survive_a_restart(profiles, tmp_path, verifier, probe):
    from sandbox.apps._store import FactoryStateStore
    profiles.add("work", ID, SECRET, "dev")
    reopened = ModalProfiles(FactoryStateStore(tmp_path), verifier=verifier, probe=probe, environ={})
    assert stored(reopened) == {"work": (ID, SECRET)} and defaults(reopened) == ["work"]


def test_a_listing_and_a_log_never_carry_a_token(profiles, verifier, caplog):
    caplog.set_level(logging.DEBUG)
    profiles.add("work", ID, SECRET)
    verifier.outcome = Unavailable("down")
    with pytest.raises(Unavailable):
        profiles.update_token("work", OTHER_ID, OTHER_SECRET)
    listing = repr(profiles.overview()) + repr(profiles.entries()) + caplog.text
    for secret in EVERY_SECRET:
        assert secret not in listing
    item = profiles.overview()["profiles"][0]
    assert item["token_secret_hint"] == "…b2c3" and item["token_id_hint"] == "…00a1"
    assert set(item) == {"name", "environment", "default", "source", "token_id_hint", "token_secret_hint", "updated_at"}
