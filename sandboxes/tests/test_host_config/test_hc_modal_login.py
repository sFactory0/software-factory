"""Modal browser sign-in: Token Flow attempts, cancellation fencing, expiry, and save failures."""

import logging
import time
from datetime import UTC, datetime, timedelta

import pytest

from modal_profile_support import (
    EVERY_SECRET,
    FakeClock,
    FakeLoginFlow,
    ID,
    OTHER_ID,
    OTHER_SECRET,
    SECRET,
    THIRD_ID,
    THIRD_SECRET,
    Rejected,
    Unavailable,
)
from sandbox.host_config import ModalProfiles
from sandbox.host_config._errors import Conflict, UnknownLoginAttempt, UnknownProfile
from sandbox.host_config._modal_login import ModalLogins, Token

pytestmark = pytest.mark.slow_sandbox


def wait_for(
    logins: ModalLogins, attempt_id: str, status: str, timeout: float = 2.0
) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        view = logins.status(attempt_id)
        if view["status"] == status:
            return view
        time.sleep(0.01)
    raise AssertionError(f"The attempt never reached {status!r}.")


def stored(profiles: ModalProfiles) -> dict[str, tuple[str, str]]:
    return {
        entry.name: (entry.token_id, entry.token_secret) for entry in profiles.entries()
    }


def test_browser_login_adds_a_profile_and_keeps_the_token_out_of_the_response(
    profiles, verifier, caplog
):
    caplog.set_level(logging.DEBUG)
    flow = FakeLoginFlow(Token(OTHER_ID, OTHER_SECRET, "acme"))
    logins = ModalLogins(flow)

    started = logins.start(profiles, "Work", "dev")
    assert (started["status"], started["mode"], started["name"], started["url"]) == (
        "waiting",
        "add",
        "work",
        FakeLoginFlow.URL,
    )
    flow.release.set()
    finished = wait_for(logins, started["id"], "success")

    assert finished["workspace"] == "acme"
    assert stored(profiles) == {"work": (OTHER_ID, OTHER_SECRET)}
    assert verifier.calls == [(OTHER_ID, OTHER_SECRET)]
    assert profiles.overview()["profiles"][0]["environment"] == "dev"
    for secret in (OTHER_ID, OTHER_SECRET, *EVERY_SECRET):
        assert secret not in repr(started) + repr(finished) + caplog.text


def test_the_attempt_carries_the_confirmation_code_and_no_credential(profiles, verifier):
    flow = FakeLoginFlow(Token(OTHER_ID, OTHER_SECRET, "acme"), code="ABCD-1234")
    logins = ModalLogins(flow)

    started = logins.start(profiles, "work", None)
    assert started["user_code"] == "ABCD-1234"
    assert set(started) == {
        "id",
        "name",
        "mode",
        "status",
        "url",
        "error",
        "expires_at",
        "workspace",
        "user_code",
    }
    flow.release.set()
    finished = wait_for(logins, started["id"], "success")

    assert finished["user_code"] == "ABCD-1234"
    for secret in (OTHER_ID, OTHER_SECRET, *EVERY_SECRET):
        assert secret not in repr(started) + repr(finished)


def test_reconnect_replaces_only_the_token(profiles, verifier):
    profiles.add("work", ID, SECRET, "dev")
    flow = FakeLoginFlow(Token(THIRD_ID, THIRD_SECRET, "acme"))
    logins = ModalLogins(flow)

    started = logins.start(profiles, "work", None, replace=True)
    assert started["mode"] == "replace"
    flow.release.set()
    wait_for(logins, started["id"], "success")

    assert stored(profiles) == {"work": (THIRD_ID, THIRD_SECRET)}
    profile = profiles.overview()["profiles"][0]
    assert (profile["environment"], profile["default"], profile["source"]) == (
        "dev",
        True,
        "saved",
    )


def test_a_failed_flow_creation_leaves_the_previous_profile_and_reports_unavailable(
    profiles, verifier
):
    profiles.add("work", ID, SECRET, "dev")
    flow = FakeLoginFlow(error=RuntimeError(f"boom {SECRET}"))
    logins = ModalLogins(flow)

    with pytest.raises(Unavailable) as raised:
        logins.start(profiles, "work", None, replace=True)
    assert SECRET not in str(raised.value)
    assert stored(profiles) == {"work": (ID, SECRET)}


@pytest.mark.parametrize(
    "action, error",
    [
        (lambda logins, profiles: logins.start(profiles, "bad name", None), Rejected),
        (lambda logins, profiles: logins.start(profiles, "work", None), Conflict),
        (
            lambda logins, profiles: logins.start(
                profiles, "ghost", None, replace=True
            ),
            UnknownProfile,
        ),
    ],
)
def test_an_invalid_target_is_refused_before_a_flow_starts(profiles, action, error):
    profiles.add("work", ID, SECRET)
    flow = FakeLoginFlow(Token(OTHER_ID, OTHER_SECRET))
    logins = ModalLogins(flow)
    with pytest.raises(error):
        action(logins, profiles)
    assert flow.calls == []


def test_only_one_sign_in_waits_at_a_time(profiles):
    first = FakeLoginFlow(Token(OTHER_ID, OTHER_SECRET))
    logins = ModalLogins(first)
    started = logins.start(profiles, "work", None)

    with pytest.raises(Conflict, match="already in progress"):
        logins.start(profiles, "play", None)

    logins.cancel(started["id"])
    first.release.set()
    assert first.finished.wait(2)

    second = FakeLoginFlow(Token(THIRD_ID, THIRD_SECRET))
    logins.flow = second
    restarted = logins.start(profiles, "play", None)
    assert restarted["status"] == "waiting"
    second.release.set()
    wait_for(logins, restarted["id"], "success")


def test_cancel_preserves_existing_credentials_even_when_late_tokens_arrive(
    profiles, verifier
):
    profiles.add("work", ID, SECRET, "dev")
    verifier.calls.clear()
    flow = FakeLoginFlow(Token(OTHER_ID, OTHER_SECRET), ignore_stop=True)
    logins = ModalLogins(flow)
    started = logins.start(profiles, "work", None, replace=True)

    cancelled = logins.cancel(started["id"])
    assert (cancelled["status"], cancelled["error"]) == (
        "cancelled",
        "Modal sign-in cancelled.",
    )

    flow.release.set()
    assert flow.finished.wait(2)
    time.sleep(0.05)
    assert logins.status(started["id"])["status"] == "cancelled"
    assert stored(profiles) == {"work": (ID, SECRET)}
    assert verifier.calls == []


def test_an_expired_attempt_discards_late_tokens(profiles):
    clock = FakeClock(datetime(2026, 12, 8, 10, 0, tzinfo=UTC))
    flow = FakeLoginFlow(Token(OTHER_ID, OTHER_SECRET), ignore_stop=True)
    logins = ModalLogins(flow, ttl=timedelta(seconds=10), now=clock)
    started = logins.start(profiles, "work", None)

    clock.value += timedelta(seconds=11)
    expired = logins.status(started["id"])
    assert (expired["status"], expired["error"]) == (
        "expired",
        "This Modal sign-in expired. Start again.",
    )

    flow.release.set()
    assert flow.finished.wait(2)
    time.sleep(0.05)
    assert stored(profiles) == {}


def test_expiry_is_checked_again_when_late_tokens_arrive(profiles):
    clock = FakeClock(datetime(2026, 12, 8, 10, 0, tzinfo=UTC))
    flow = FakeLoginFlow(Token(OTHER_ID, OTHER_SECRET), ignore_stop=True)
    logins = ModalLogins(flow, ttl=timedelta(seconds=10), now=clock)
    started = logins.start(profiles, "work", None)

    clock.value += timedelta(seconds=11)
    flow.release.set()
    assert flow.finished.wait(2)
    time.sleep(0.05)
    assert stored(profiles) == {}
    assert logins.status(started["id"])["status"] == "expired"


def test_a_rejected_returned_token_keeps_the_previous_profile(profiles, verifier):
    profiles.add("work", ID, SECRET)
    verifier.outcome = Rejected("Modal rejected this token ID and secret.")
    flow = FakeLoginFlow(Token(OTHER_ID, OTHER_SECRET))
    logins = ModalLogins(flow)
    started = logins.start(profiles, "work", None, replace=True)
    flow.release.set()

    failed = wait_for(logins, started["id"], "error")
    assert failed["error"] == "Modal rejected this token ID and secret."
    assert stored(profiles) == {"work": (ID, SECRET)}


def test_an_unknown_attempt_cannot_be_read_or_cancelled(profiles):
    logins = ModalLogins(FakeLoginFlow())
    for action in (logins.status, logins.cancel):
        with pytest.raises(UnknownLoginAttempt):
            action("missing")


def test_the_token_helper_never_reveals_its_values_in_repr():
    rendered = repr(Token(OTHER_ID, OTHER_SECRET, "acme"))
    assert OTHER_ID not in rendered and OTHER_SECRET not in rendered
