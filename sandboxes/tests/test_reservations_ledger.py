"""The Factory Host reservation ledger against real SQLite files and an injected clock (ADR 0188)."""

from concurrent.futures import ThreadPoolExecutor
import stat
import threading

import pytest

from sandbox.factory_reservations import (
    DEFAULT_TTL_SECONDS,
    ReservationConflict,
    ReservationLedger,
    ReservationRefused,
)

pytestmark = pytest.mark.slow_sandbox

HOUR = 3600


class Clock:
    def __init__(self, now: float = 1_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def ledger(tmp_path, clock):
    return ReservationLedger(tmp_path / "state" / "factory-reservations.sqlite3", clock=clock)


def _acquire(ledger, scope="live", owner="agent-a", purpose="verify the live factory", ttl=DEFAULT_TTL_SECONDS):
    return ledger.acquire(scope=scope, owner=owner, purpose=purpose, ttl_seconds=ttl)


def test_an_acquired_reservation_is_active_and_its_token_is_never_stored(ledger):
    held = _acquire(ledger)

    assert held["state"] == "active"
    assert held["scope"] == "live"
    assert held["token"]
    raw = b"".join(path.read_bytes() for path in ledger.path.parent.glob(ledger.path.name + "*"))
    assert held["token"].encode() not in raw
    assert stat.S_IMODE(ledger.path.stat().st_mode) == 0o600


def test_a_second_reservation_of_the_same_scope_is_refused_with_the_holder(ledger):
    _acquire(ledger, owner="agent-a", purpose="verify live")

    with pytest.raises(ReservationConflict) as refused:
        _acquire(ledger, owner="agent-b", purpose="deploy live")

    message = str(refused.value)
    assert "agent-a" in message and "verify live" in message
    assert refused.value.holders[0]["owner"] == "agent-a"


def test_live_and_staging_reservations_coexist(ledger):
    _acquire(ledger, scope="live")

    staging = _acquire(ledger, scope="staging", owner="agent-b")

    assert staging["state"] == "active"
    assert {row["scope"] for row in ledger.status()} == {"live", "staging"}


@pytest.mark.parametrize("held_scope", ["live", "staging"])
def test_a_factory_host_reservation_is_refused_while_either_factory_is_reserved(ledger, held_scope):
    _acquire(ledger, scope=held_scope)

    with pytest.raises(ReservationConflict):
        _acquire(ledger, scope="host", owner="maintainer")


@pytest.mark.parametrize("held_scope", ["live", "staging"])
def test_a_factory_reservation_is_refused_while_the_factory_host_is_reserved(ledger, held_scope):
    _acquire(ledger, scope="host")

    with pytest.raises(ReservationConflict):
        _acquire(ledger, scope=held_scope)


def test_a_stale_reservation_still_blocks_and_the_message_points_to_takeover(ledger, clock):
    _acquire(ledger, ttl=600)
    clock.advance(601)

    assert ledger.status()[0]["state"] == "stale"
    with pytest.raises(ReservationConflict, match="takeover"):
        _acquire(ledger, owner="agent-b")


def test_renewing_moves_the_expiry_so_the_reservation_stays_active(ledger, clock):
    held = _acquire(ledger, ttl=600)
    clock.advance(500)

    renewed = ledger.renew(reservation_id=held["id"], token=held["token"], ttl_seconds=600)
    clock.advance(500)

    assert renewed["state"] == "active"
    assert ledger.status()[0]["state"] == "active"


def test_renewing_with_a_wrong_token_is_refused_and_the_message_does_not_reveal_existence(ledger):
    held = _acquire(ledger)

    with pytest.raises(ReservationRefused, match="Unknown reservation or wrong token") as wrong_token:
        ledger.renew(reservation_id=held["id"], token="not-the-token")
    with pytest.raises(ReservationRefused, match="Unknown reservation or wrong token") as unknown:
        ledger.renew(reservation_id="0" * 32, token="not-the-token")

    assert str(wrong_token.value) == str(unknown.value)


def test_releasing_frees_the_scope_for_the_next_holder(ledger):
    held = _acquire(ledger)

    released = ledger.release(reservation_id=held["id"], token=held["token"])
    successor = _acquire(ledger, owner="agent-b")

    assert released["state"] == "released"
    assert released["release_reason"] == "released"
    assert successor["state"] == "active"


def test_a_released_reservation_cannot_be_renewed_and_releasing_it_again_is_harmless(ledger):
    held = _acquire(ledger)
    ledger.release(reservation_id=held["id"], token=held["token"])

    with pytest.raises(ReservationRefused, match="released"):
        ledger.renew(reservation_id=held["id"], token=held["token"])
    assert ledger.release(reservation_id=held["id"], token=held["token"])["state"] == "released"


def test_releasing_with_another_agents_token_does_not_free_the_scope(ledger):
    _acquire(ledger)
    other = _acquire(ledger, scope="staging", owner="agent-b")

    with pytest.raises(ReservationRefused):
        ledger.release(reservation_id=other["id"], token="wrong")

    assert {row["scope"] for row in ledger.status()} == {"live", "staging"}


def test_takeover_requires_explicit_confirmation_even_for_a_stale_reservation(ledger, clock):
    held = _acquire(ledger, ttl=600)
    clock.advance(601)

    with pytest.raises(ReservationRefused, match="confirm-previous-work-stopped"):
        ledger.takeover(reservation_id=held["id"], owner="agent-b", purpose="recover", confirmed=False)


def test_takeover_is_refused_while_the_holder_is_still_active(ledger):
    held = _acquire(ledger, ttl=600)

    with pytest.raises(ReservationRefused, match="still active"):
        ledger.takeover(reservation_id=held["id"], owner="agent-b", purpose="recover", confirmed=True)


def test_takeover_of_a_stale_reservation_replaces_it_and_the_old_token_stops_working(ledger, clock):
    old = _acquire(ledger, ttl=600)
    clock.advance(601)

    successor = ledger.takeover(
        reservation_id=old["id"], owner="agent-b", purpose="recover", ttl_seconds=600, confirmed=True,
    )

    assert successor["taken_over"] == old["id"]
    assert successor["state"] == "active"
    states = {row["id"]: row for row in ledger.status()}
    assert old["id"] not in states
    assert states[successor["id"]]["owner"] == "agent-b"
    with pytest.raises(ReservationRefused):
        ledger.renew(reservation_id=old["id"], token=old["token"])


def test_verify_accepts_an_active_reservation_for_its_own_scope_only(ledger):
    live = _acquire(ledger, scope="live")

    assert ledger.verify(reservation_id=live["id"], token=live["token"], scope="live")["state"] == "active"
    with pytest.raises(ReservationRefused, match="covers the Live Factory, not the Staging Factory"):
        ledger.verify(reservation_id=live["id"], token=live["token"], scope="staging")


def test_a_factory_host_reservation_covers_work_on_either_factory(ledger):
    host = _acquire(ledger, scope="host", owner="maintainer")

    assert ledger.verify(reservation_id=host["id"], token=host["token"], scope="live")["state"] == "active"
    assert ledger.verify(reservation_id=host["id"], token=host["token"], scope="staging")["state"] == "active"


def test_verify_refuses_a_stale_reservation_so_its_owner_stops_new_operations(ledger, clock):
    held = _acquire(ledger, ttl=600)
    clock.advance(601)

    with pytest.raises(ReservationRefused, match="is stale"):
        ledger.verify(reservation_id=held["id"], token=held["token"], scope="live")


def test_verify_refuses_a_factory_reservation_for_host_maintenance(ledger):
    live = _acquire(ledger, scope="live")

    with pytest.raises(ReservationRefused):
        ledger.verify(reservation_id=live["id"], token=live["token"], scope="host")


@pytest.mark.parametrize("ttl", [0, 59, 24 * HOUR + 1, -600])
def test_a_reservation_lasts_between_one_minute_and_twenty_four_hours(ledger, ttl):
    with pytest.raises(ValueError, match="between 60 and 86400 seconds"):
        _acquire(ledger, ttl=ttl)


def test_check_reports_a_conflict_without_creating_a_reservation(ledger):
    _acquire(ledger, scope="host")

    with pytest.raises(ReservationConflict):
        ledger.check(scope="live")
    assert [row["scope"] for row in ledger.status()] == ["host"]


def test_concurrent_acquires_of_one_scope_have_exactly_one_winner(tmp_path):
    """SQLite's BEGIN IMMEDIATE serializes the check and the insert, so no two agents both succeed."""
    ledger = ReservationLedger(tmp_path / "state" / "factory-reservations.sqlite3")
    contenders = 8
    start = threading.Barrier(contenders)

    def race(index: int):
        start.wait()
        try:
            return _acquire(ledger, owner=f"agent-{index}")["id"]
        except ReservationConflict:
            return None

    with ThreadPoolExecutor(max_workers=contenders) as pool:
        winners = [value for value in pool.map(race, range(contenders)) if value]

    assert len(winners) == 1
    assert len(ledger.status(scope="live")) == 1
