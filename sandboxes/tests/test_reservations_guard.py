"""The command guard holds a scope around one command, or honours a session reservation from the environment (ADR 0188)."""

import threading

import pytest

from sandbox.factory_reservations import (
    ReservationConflict,
    ReservationLedger,
    ReservationRefused,
    ReservationUnavailable,
    held,
)
from sandbox.factory_reservations._guard import OWNER_ENV, RESERVATION_ID_ENV, RESERVATION_TOKEN_ENV

pytestmark = pytest.mark.slow_sandbox


class CountingLedger(ReservationLedger):
    """Real ledger behaviour; counts heartbeats so the test can see the guard renewing while work runs."""

    def __init__(self, path):
        super().__init__(path)
        self.renewals = 0
        self.renewed = threading.Event()

    def renew(self, **kwargs):
        self.renewals += 1
        self.renewed.set()
        return super().renew(**kwargs)


@pytest.fixture
def ledger(factory_reservation_ledger):
    return factory_reservation_ledger


def test_the_guard_holds_the_scope_while_the_command_runs_and_releases_it_afterwards(ledger):
    seen_during = []

    with held(ledger, scope="live", purpose="Live Factory deploy", environ={}) as record:
        seen_during = [row["scope"] for row in ledger.status()]

    assert seen_during == ["live"]
    assert record["purpose"] == "Live Factory deploy"
    assert ledger.status() == []


def test_the_guard_records_the_owner_it_was_given(ledger):
    with held(ledger, scope="staging", purpose="deploy", owner="deployment worker", environ={}):
        assert ledger.status()[0]["owner"] == "deployment worker"


def test_the_command_does_not_run_when_another_holder_owns_the_scope(ledger):
    ledger.acquire(scope="live", owner="agent-a", purpose="verify", ttl_seconds=600)
    ran = []

    with pytest.raises(ReservationConflict, match="agent-a"):
        with held(ledger, scope="live", purpose="deploy", environ={}):
            ran.append(True)

    assert ran == []


def test_the_reservation_is_released_even_when_the_command_fails(ledger):
    with pytest.raises(RuntimeError, match="deploy broke"):
        with held(ledger, scope="live", purpose="deploy", environ={}):
            raise RuntimeError("deploy broke")

    assert ledger.status() == []


def test_a_failed_release_warns_without_hiding_the_command_error(ledger, capsys):
    class ReleaseFails(ReservationLedger):
        def release(self, **kwargs):
            raise ReservationUnavailable("network down")

    failing = ReleaseFails(ledger.path)

    with pytest.raises(RuntimeError, match="deploy broke"):
        with held(failing, scope="live", purpose="deploy", environ={}):
            raise RuntimeError("deploy broke")

    assert "could not release" in capsys.readouterr().err


def test_the_heartbeat_renews_the_reservation_while_a_long_command_runs(tmp_path):
    counting = CountingLedger(tmp_path / "state" / "factory-reservations.sqlite3")

    with held(counting, scope="live", purpose="long deploy", environ={}, heartbeat_seconds=0.01):
        assert counting.renewed.wait(timeout=10)

    assert counting.renewals >= 1
    assert counting.status() == []


def test_a_session_reservation_from_the_environment_is_verified_and_not_released(ledger):
    session = ledger.acquire(scope="staging", owner="agent-a", purpose="verify staging", ttl_seconds=600)
    environ = {RESERVATION_ID_ENV: session["id"], RESERVATION_TOKEN_ENV: session["token"]}

    with held(ledger, scope="staging", purpose="Staging Factory deploy", environ=environ) as record:
        assert record["id"] == session["id"]

    assert [row["id"] for row in ledger.status()] == [session["id"]]


def test_a_session_reservation_for_another_factory_is_refused_rather_than_bypassed(ledger):
    session = ledger.acquire(scope="staging", owner="agent-a", purpose="verify staging", ttl_seconds=600)
    environ = {RESERVATION_ID_ENV: session["id"], RESERVATION_TOKEN_ENV: session["token"]}

    with pytest.raises(ReservationRefused, match="covers the Staging Factory, not the Live Factory"):
        with held(ledger, scope="live", purpose="Live Factory deploy", environ=environ):
            pass


def test_a_session_reservation_id_without_its_token_is_refused(ledger):
    with pytest.raises(ReservationRefused, match=RESERVATION_TOKEN_ENV):
        with held(ledger, scope="live", purpose="deploy", environ={RESERVATION_ID_ENV: "abc"}):
            pass


def test_an_unreachable_ledger_still_stops_the_command_before_it_changes_anything():
    class Unreachable:
        def acquire(self, **kwargs):
            raise ReservationUnavailable("did not answer")

    ran = []

    with pytest.raises(ReservationUnavailable, match="did not answer"):
        with held(Unreachable(), scope="live", purpose="Live Factory deploy", environ={}):
            ran.append(True)

    assert ran == []


def test_the_owner_from_the_environment_labels_an_automatic_reservation(ledger):
    environ = {OWNER_ENV: "T3 thread 42"}

    with held(ledger, scope="host", purpose="upgrade", environ=environ):
        assert ledger.status()[0]["owner"] == "T3 thread 42"
